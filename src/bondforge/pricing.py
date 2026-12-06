"""Deterministic high-precision bond pricing and safeguarded YTM solver."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from typing import Mapping, Sequence

from scipy.optimize import brentq

from bondforge.calendars import HolidayCalendar
from bondforge.conventions import DECIMAL_PRECISION, year_fraction
from bondforge.exceptions import ConvergenceError, ValidationError
from bondforge.models import (
    BondTermSheet,
    CashFlow,
    CompoundingConvention,
    CouponFrequency,
    CouponType,
    DayCountConvention,
    PrecisionMode,
    PriceQuoteType,
    PricingResult,
)
from bondforge.schedules import _compute_step_up_coupon, generate_cashflows
from bondforge.yield_curve import YieldCurve

QUANTIZE_CENT = Decimal("0.00000001")
QUANTIZE_RATE = Decimal("0.000000000001")


@dataclass(frozen=True)
class _DiscountTerm:
    """Internal discounted cash-flow term with exact exponent or time fraction."""

    amount: Decimal
    exponent: Decimal
    time_years: Decimal


def compute_year_fraction_basic(
    start: date,
    end: date,
    convention: DayCountConvention,
) -> Decimal:
    """Backward-compatible wrapper delegating to `bondforge.conventions.year_fraction`."""
    return year_fraction(start, end, convention)


def generate_basic_schedule(term_sheet: BondTermSheet) -> tuple[CashFlow, ...]:
    """Backward-compatible wrapper delegating to `bondforge.schedules.generate_cashflows`."""
    return generate_cashflows(term_sheet)


def _resolve_compounding_frequency(term_sheet: BondTermSheet, override: int | None) -> int:
    if override is not None:
        if override <= 0:
            raise ValidationError("compounding_frequency must be a positive integer")
        return override
    if term_sheet.frequency == CouponFrequency.AT_MATURITY:
        return 1
    return term_sheet.frequency.value


def _freq_param(term_sheet: BondTermSheet) -> CouponFrequency | None:
    return None if term_sheet.frequency == CouponFrequency.AT_MATURITY else term_sheet.frequency


def _is_settlement_ex_dividend(cf: CashFlow, settlement_date: date) -> bool:
    return (
        cf.ex_dividend_date is not None
        and cf.ex_dividend_date <= settlement_date < cf.payment_date
    )


def _compute_accrued_and_ex_div(
    term_sheet: BondTermSheet,
    settlement_date: date,
    flows: Sequence[CashFlow],
) -> tuple[Decimal, bool]:
    """Compute contractual accrued interest and ex-dividend entitlement flag."""
    if settlement_date < term_sheet.issue_date:
        raise ValidationError(
            f"settlement_date ({settlement_date}) precedes issue_date ({term_sheet.issue_date})"
        )
    if settlement_date >= term_sheet.maturity_date:
        raise ValidationError(
            f"settlement_date ({settlement_date}) must be strictly before "
            f"maturity_date ({term_sheet.maturity_date})"
        )

    freq_arg = _freq_param(term_sheet)
    with localcontext() as ctx:
        ctx.prec = DECIMAL_PRECISION
        for cf in flows:
            if cf.accrual_start <= settlement_date < cf.payment_date:
                ex_div = _is_settlement_ex_dividend(cf, settlement_date)
                if term_sheet.coupon_type == CouponType.ZERO_COUPON or cf.coupon_rate == Decimal("0"):
                    return Decimal("0"), ex_div

                ref_s = cf.reference_start or cf.accrual_start
                ref_e = cf.reference_end or cf.accrual_end

                if ex_div:
                    if settlement_date >= cf.accrual_end:
                        return Decimal("0"), True
                    rem_dcf = year_fraction(
                        settlement_date,
                        cf.accrual_end,
                        term_sheet.day_count,
                        frequency=freq_arg,
                        ref_start=ref_s,
                        ref_end=ref_e,
                        end_of_month=term_sheet.end_of_month,
                        maturity_date=term_sheet.maturity_date,
                    )
                    return -(cf.remaining_principal * cf.coupon_rate * rem_dcf), True

                if settlement_date == cf.accrual_start:
                    return Decimal("0"), False
                if settlement_date >= cf.accrual_end:
                    return cf.coupon_amount, False

                dcf = year_fraction(
                    cf.accrual_start,
                    settlement_date,
                    term_sheet.day_count,
                    frequency=freq_arg,
                    ref_start=ref_s,
                    ref_end=ref_e,
                    end_of_month=term_sheet.end_of_month,
                    maturity_date=term_sheet.maturity_date,
                )
                if term_sheet.coupon_type == CouponType.STEP_UP and term_sheet.step_schedule:
                    accrued_amt, _ = _compute_step_up_coupon(
                        term_sheet,
                        cf.accrual_start,
                        settlement_date,
                        ref_s,
                        ref_e,
                        cf.remaining_principal,
                        dcf,
                    )
                    return accrued_amt, False
                return cf.remaining_principal * cf.coupon_rate * dcf, False

    return Decimal("0"), False


def compute_accrued_interest(
    term_sheet: BondTermSheet,
    settlement_date: date,
    schedule: Sequence[CashFlow] | None = None,
    *,
    calendar: HolidayCalendar | None = None,
    custom_calendars: Mapping[str, HolidayCalendar] | None = None,
    fixings: Mapping[date, Decimal] | None = None,
) -> Decimal:
    """Compute contractual accrued interest (negative during ex-dividend shut periods)."""
    flows = (
        schedule
        if schedule is not None
        else generate_cashflows(
            term_sheet,
            calendar=calendar,
            custom_calendars=custom_calendars,
            fixings=fixings,
        )
    )
    accrued, _ = _compute_accrued_and_ex_div(term_sheet, settlement_date, flows)
    return accrued


def _build_discount_terms(
    term_sheet: BondTermSheet,
    settlement_date: date,
    schedule: Sequence[CashFlow],
    compounding_freq: int,
    use_street_convention: bool,
) -> list[_DiscountTerm]:
    """Precompute discounting exponents and time-to-cash-flow fractions from settlement."""
    remaining = [cf for cf in schedule if cf.payment_date > settlement_date]
    if not remaining:
        raise ValidationError("No remaining cash flows strictly after settlement_date")

    freq_arg = _freq_param(term_sheet)
    with localcontext() as ctx:
        ctx.prec = DECIMAL_PRECISION
        m_dec = Decimal(compounding_freq)
        terms: list[_DiscountTerm] = []

        first_cf = remaining[0]
        ref_s0 = first_cf.reference_start or first_cf.accrual_start
        ref_e0 = first_cf.reference_end or first_cf.accrual_end
        full_period_dcf = year_fraction(
            first_cf.accrual_start,
            first_cf.accrual_end,
            term_sheet.day_count,
            frequency=freq_arg,
            ref_start=ref_s0,
            ref_end=ref_e0,
            end_of_month=term_sheet.end_of_month,
            maturity_date=term_sheet.maturity_date,
        )
        rem_period_dcf = (
            year_fraction(
                settlement_date,
                first_cf.payment_date,
                term_sheet.day_count,
                frequency=freq_arg,
                ref_start=ref_s0,
                ref_end=ref_e0,
                end_of_month=term_sheet.end_of_month,
                maturity_date=term_sheet.maturity_date,
            )
            if first_cf.payment_date >= settlement_date
            else Decimal("0")
        )
        can_use_street = (
            use_street_convention
            and term_sheet.coupon_type != CouponType.ZERO_COUPON
            and term_sheet.frequency != CouponFrequency.AT_MATURITY
            and not term_sheet.amortization_schedule
            and full_period_dcf > Decimal("0")
            and not any(cf.is_stub for cf in remaining)
        )

        if can_use_street:
            w = rem_period_dcf / full_period_dcf
            for idx, cf in enumerate(remaining):
                amt = (
                    cf.principal_amount
                    if idx == 0 and _is_settlement_ex_dividend(cf, settlement_date)
                    else cf.total_amount
                )
                if amt == Decimal("0"):
                    continue
                exponent = w + Decimal(idx)
                t_years = exponent / m_dec
                terms.append(_DiscountTerm(amount=amt, exponent=exponent, time_years=t_years))
        else:
            for idx, cf in enumerate(remaining):
                amt = (
                    cf.principal_amount
                    if idx == 0 and _is_settlement_ex_dividend(cf, settlement_date)
                    else cf.total_amount
                )
                if amt == Decimal("0"):
                    continue
                t_years = year_fraction(
                    settlement_date,
                    cf.payment_date,
                    term_sheet.day_count,
                    frequency=freq_arg,
                    ref_start=cf.reference_start or cf.accrual_start,
                    ref_end=cf.reference_end or cf.accrual_end,
                    end_of_month=term_sheet.end_of_month,
                    maturity_date=term_sheet.maturity_date,
                )
                exponent = m_dec * t_years
                terms.append(_DiscountTerm(amount=amt, exponent=exponent, time_years=t_years))

        if not terms:
            raise ValidationError("No positive remaining cash flows payable to buyer after settlement_date")
        return terms


def _evaluate_pv_decimal(
    terms: Sequence[_DiscountTerm],
    ytm: Decimal,
    compounding_freq: int,
    compounding: CompoundingConvention,
) -> Decimal:
    """Evaluate exact present value using 28-digit Decimal arithmetic."""
    with localcontext() as ctx:
        ctx.prec = DECIMAL_PRECISION
        total = Decimal("0")
        if compounding == CompoundingConvention.CONTINUOUS:
            for term in terms:
                df = (-ytm * term.time_years).exp()
                total += term.amount * df
            return total

        m_dec = Decimal(compounding_freq)
        base = Decimal("1") + (ytm / m_dec)
        if base <= Decimal("0"):
            raise ValidationError(
                f"Yield ({ytm}) violates compounding domain: 1 + y/m must be positive"
            )
        # Fast recurrence when exponents increment by +1 (street convention): DF_k = DF_{k-1} / base
        if len(terms) > 1 and all(
            terms[i].exponent - terms[i - 1].exponent == Decimal("1")
            for i in range(1, len(terms))
        ):
            df = base ** (-terms[0].exponent)
            for term in terms:
                total += term.amount * df
                df = df / base
            return total

        for term in terms:
            df = base ** (-term.exponent)
            total += term.amount * df
        return total


def _evaluate_pv_and_deriv_float(
    terms_float: Sequence[tuple[float, float, float]],
    y: float,
    compounding_freq: int,
    compounding: CompoundingConvention,
) -> tuple[float, float]:
    """Fast float64 present value and analytical first derivative dP/dy for root solving."""
    pv = 0.0
    dpv = 0.0
    if compounding == CompoundingConvention.CONTINUOUS:
        for amt, _, t in terms_float:
            exponent = -y * t
            if exponent > 700.0:
                return math.inf, -math.inf
            df = math.exp(exponent)
            pv += amt * df
            dpv -= t * amt * df
        return pv, dpv

    m = float(compounding_freq)
    base = 1.0 + y / m
    if base <= 0.0:
        raise ValidationError(f"Yield ({y}) violates compounding domain 1 + y/m > 0")
    inv_base = 1.0 / base
    log_base = math.log(base)
    for amt, exp_val, _ in terms_float:
        neg_log_df = -exp_val * log_base
        if neg_log_df > 700.0:
            return math.inf, -math.inf
        df = math.exp(neg_log_df)
        pv += amt * df
        dpv -= (exp_val / m) * amt * df * inv_base
    return pv, dpv


def price_from_yield(
    term_sheet: BondTermSheet,
    settlement_date: date,
    ytm: Decimal | float | str,
    *,
    compounding: CompoundingConvention = CompoundingConvention.PERIODIC,
    compounding_frequency: int | None = None,
    use_street_convention: bool = True,
    schedule: Sequence[CashFlow] | None = None,
    calendar: HolidayCalendar | None = None,
    custom_calendars: Mapping[str, HolidayCalendar] | None = None,
    fixings: Mapping[date, Decimal] | None = None,
    quantize_output: bool = False,
) -> PricingResult:
    """Deterministically price a bond given a flat Yield to Maturity (Decimal mode)."""
    y_dec = ytm if isinstance(ytm, Decimal) else Decimal(str(ytm))
    if not y_dec.is_finite():
        raise ValidationError(f"Yield must be finite, got {ytm}")

    flows = (
        tuple(schedule)
        if schedule is not None
        else generate_cashflows(
            term_sheet,
            calendar=calendar,
            custom_calendars=custom_calendars,
            fixings=fixings,
        )
    )
    comp_freq = _resolve_compounding_frequency(term_sheet, compounding_frequency)
    accrued, is_ex_div = _compute_accrued_and_ex_div(term_sheet, settlement_date, flows)
    terms = _build_discount_terms(
        term_sheet, settlement_date, flows, comp_freq, use_street_convention
    )
    dirty = _evaluate_pv_decimal(terms, y_dec, comp_freq, compounding)
    clean = dirty - accrued

    if quantize_output:
        dirty = dirty.quantize(QUANTIZE_CENT, rounding=ROUND_HALF_EVEN)
        accrued = accrued.quantize(QUANTIZE_CENT, rounding=ROUND_HALF_EVEN)
        clean = dirty - accrued

    return PricingResult(
        bond_id=term_sheet.bond_id,
        settlement_date=settlement_date,
        dirty_price=dirty,
        clean_price=clean,
        accrued_interest=accrued,
        ytm=y_dec,
        compounding=compounding,
        day_count=term_sheet.day_count,
        precision_mode=PrecisionMode.DECIMAL,
        remaining_cashflows=len(terms),
        is_ex_dividend=is_ex_div,
        provenance={
            "method": "flat_ytm_decimal",
            "compounding_frequency": str(comp_freq),
            "street_convention": str(use_street_convention),
            "calendar_id": calendar.calendar_id if calendar else term_sheet.calendar_id,
        },
    )


def solve_ytm(
    term_sheet: BondTermSheet,
    settlement_date: date,
    target_price: Decimal | float | str,
    *,
    quote_type: PriceQuoteType = PriceQuoteType.CLEAN,
    compounding: CompoundingConvention = CompoundingConvention.PERIODIC,
    compounding_frequency: int | None = None,
    use_street_convention: bool = True,
    schedule: Sequence[CashFlow] | None = None,
    calendar: HolidayCalendar | None = None,
    custom_calendars: Mapping[str, HolidayCalendar] | None = None,
    fixings: Mapping[date, Decimal] | None = None,
    tol: Decimal = Decimal("1e-12"),
    max_iter: int = 100,
) -> PricingResult:
    """Solve YTM from a clean or dirty price using safeguarded Newton-Raphson + Brent fallback."""
    target_dec = target_price if isinstance(target_price, Decimal) else Decimal(str(target_price))
    if not target_dec.is_finite():
        raise ValidationError(f"target_price must be finite, got {target_price}")

    flows = (
        tuple(schedule)
        if schedule is not None
        else generate_cashflows(
            term_sheet,
            calendar=calendar,
            custom_calendars=custom_calendars,
            fixings=fixings,
        )
    )
    comp_freq = _resolve_compounding_frequency(term_sheet, compounding_frequency)
    accrued, is_ex_div = _compute_accrued_and_ex_div(term_sheet, settlement_date, flows)
    terms = _build_discount_terms(
        term_sheet, settlement_date, flows, comp_freq, use_street_convention
    )

    with localcontext() as ctx:
        ctx.prec = DECIMAL_PRECISION
        target_dirty = target_dec + accrued if quote_type == PriceQuoteType.CLEAN else target_dec
        if target_dirty <= Decimal("0"):
            raise ValidationError(
                f"Target dirty price ({target_dirty}) must be strictly positive"
            )

        target_float = float(target_dirty)
        terms_float = [(float(t.amount), float(t.exponent), float(t.time_years)) for t in terms]

        lo = -2.0 if compounding == CompoundingConvention.CONTINUOUS else -0.99 * float(comp_freq)
        hi = 5.0

        def residual(y: float) -> float:
            pv, _ = _evaluate_pv_and_deriv_float(terms_float, y, comp_freq, compounding)
            return pv - target_float

        while residual(lo) < 0.0:
            if compounding == CompoundingConvention.CONTINUOUS:
                lo -= 2.0
                if lo < -50.0:
                    raise ConvergenceError("Target price exceeds upper yield domain bound")
            else:
                gap = lo + float(comp_freq)
                if gap <= 1e-12:
                    raise ConvergenceError(
                        "Target price cannot be achieved within periodic compounding domain y > -m"
                    )
                lo = -float(comp_freq) + gap * 0.1

        while residual(hi) > 0.0:
            hi *= 2.0
            if hi > 1000.0:
                raise ConvergenceError("Target price implies extreme yield > 100000%")

        ref_coupon_rate = flows[0].coupon_rate if flows else term_sheet.coupon_rate
        guess = float(ref_coupon_rate * term_sheet.face_value / target_dirty)
        if not (lo < guess < hi):
            guess = 0.5 * (lo + hi)

        y_curr = guess
        b_lo, b_hi = lo, hi
        converged_float = False

        for _ in range(max_iter):
            pv_val, dpv_val = _evaluate_pv_and_deriv_float(terms_float, y_curr, comp_freq, compounding)
            diff = pv_val - target_float
            if abs(diff) <= 1e-13 * max(1.0, target_float):
                converged_float = True
                break

            if diff > 0.0:
                b_lo = max(b_lo, y_curr)
            else:
                b_hi = min(b_hi, y_curr)

            if abs(dpv_val) > 1e-18:
                y_cand = y_curr - diff / dpv_val
                if b_lo < y_cand < b_hi:
                    y_curr = y_cand
                    continue

            y_curr = float(brentq(residual, b_lo, b_hi, xtol=1e-14, rtol=1e-14, maxiter=200))
            converged_float = True
            break

        if not converged_float:
            y_curr = float(brentq(residual, b_lo, b_hi, xtol=1e-14, rtol=1e-14, maxiter=200))

        y_dec = Decimal(str(y_curr))
        m_dec = Decimal(comp_freq)
        best_err = abs(_evaluate_pv_decimal(terms, y_dec, comp_freq, compounding) - target_dirty)
        for _ in range(6):
            pv_dec = _evaluate_pv_decimal(terms, y_dec, comp_freq, compounding)
            err = pv_dec - target_dirty
            if abs(err) <= tol * max(Decimal("1"), target_dirty):
                break
            deriv_dec = Decimal("0")
            if compounding == CompoundingConvention.CONTINUOUS:
                for t in terms:
                    df = (-y_dec * t.time_years).exp()
                    deriv_dec -= t.time_years * t.amount * df
            else:
                base = Decimal("1") + (y_dec / m_dec)
                for t in terms:
                    df = base ** (-t.exponent)
                    deriv_dec -= (t.exponent / m_dec) * t.amount * df / base
            if deriv_dec == Decimal("0"):
                break
            y_next = y_dec - (err / deriv_dec)
            if compounding != CompoundingConvention.CONTINUOUS and (
                Decimal("1") + y_next / m_dec
            ) <= Decimal("0"):
                break
            next_err = abs(_evaluate_pv_decimal(terms, y_next, comp_freq, compounding) - target_dirty)
            if next_err <= best_err:
                y_dec = y_next
                best_err = next_err
            else:
                break

        final_dirty = _evaluate_pv_decimal(terms, y_dec, comp_freq, compounding)
        final_clean = final_dirty - accrued

    return PricingResult(
        bond_id=term_sheet.bond_id,
        settlement_date=settlement_date,
        dirty_price=final_dirty,
        clean_price=final_clean,
        accrued_interest=accrued,
        ytm=y_dec,
        compounding=compounding,
        day_count=term_sheet.day_count,
        precision_mode=PrecisionMode.DECIMAL,
        remaining_cashflows=len(terms),
        is_ex_dividend=is_ex_div,
        provenance={
            "method": "safeguarded_newton_brent_decimal",
            "quote_type": quote_type.value,
            "compounding_frequency": str(comp_freq),
            "street_convention": str(use_street_convention),
            "calendar_id": calendar.calendar_id if calendar else term_sheet.calendar_id,
        },
    )


def price_from_curve(
    term_sheet: BondTermSheet,
    settlement_date: date,
    curve: YieldCurve,
    *,
    credit_spread: Decimal | float | str = Decimal("0"),
    schedule: Sequence[CashFlow] | None = None,
    calendar: HolidayCalendar | None = None,
    custom_calendars: Mapping[str, HolidayCalendar] | None = None,
    fixings: Mapping[date, Decimal] | None = None,
    quantize_output: bool = False,
) -> PricingResult:
    """Deterministically price a bond by discounting contractual cash flows off a validated YieldCurve.

    Normalizes curve discount factors relative to `settlement_date`:
        DF(settlement -> payment) = DF(valuation -> payment) / DF(valuation -> settlement)
    and keeps `ytm=None` to avoid conflating curve valuation with flat-YTM valuation.
    """
    if term_sheet.currency != curve.metadata.currency:
        raise ValidationError(
            f"Currency mismatch: bond {term_sheet.bond_id!r} ({term_sheet.currency}) "
            f"vs curve {curve.metadata.curve_id!r} ({curve.metadata.currency})"
        )
    if settlement_date < curve.metadata.valuation_date:
        raise ValidationError(
            f"settlement_date ({settlement_date}) cannot precede curve valuation_date ({curve.metadata.valuation_date})"
        )

    spread_dec = credit_spread if isinstance(credit_spread, Decimal) else Decimal(str(credit_spread))
    if not spread_dec.is_finite():
        raise ValidationError(f"credit_spread must be finite, got {credit_spread}")

    flows = (
        tuple(schedule)
        if schedule is not None
        else generate_cashflows(
            term_sheet,
            calendar=calendar,
            custom_calendars=custom_calendars,
            fixings=fixings,
        )
    )
    accrued, is_ex_div = _compute_accrued_and_ex_div(term_sheet, settlement_date, flows)

    remaining = [cf for cf in flows if cf.payment_date > settlement_date]
    if not remaining:
        raise ValidationError("No remaining cash flows strictly after settlement_date")

    with localcontext() as ctx:
        ctx.prec = DECIMAL_PRECISION
        df_settle = curve.discount_factor(settlement_date)
        if df_settle <= Decimal("0"):
            raise ValidationError("Settlement discount factor must be strictly positive")

        dirty = Decimal("0")
        counted_flows = 0

        for idx, cf in enumerate(remaining):
            amt = (
                cf.principal_amount
                if idx == 0 and _is_settlement_ex_dividend(cf, settlement_date)
                else cf.total_amount
            )
            if amt == Decimal("0"):
                continue

            df_val_to_cf = curve.discount_factor(cf.payment_date)
            df_rel = df_val_to_cf / df_settle
            if spread_dec != Decimal("0"):
                t_cf = year_fraction(settlement_date, cf.payment_date, curve.metadata.day_count)
                df_rel = df_rel * (-spread_dec * t_cf).exp()

            dirty += amt * df_rel
            counted_flows += 1

        if counted_flows == 0:
            raise ValidationError(
                "No positive remaining cash flows payable to buyer after settlement_date"
            )

        clean = dirty - accrued
        if quantize_output:
            dirty = dirty.quantize(QUANTIZE_CENT, rounding=ROUND_HALF_EVEN)
            accrued = accrued.quantize(QUANTIZE_CENT, rounding=ROUND_HALF_EVEN)
            clean = dirty - accrued

    return PricingResult(
        bond_id=term_sheet.bond_id,
        settlement_date=settlement_date,
        dirty_price=dirty,
        clean_price=clean,
        accrued_interest=accrued,
        ytm=None,
        compounding=curve.metadata.compounding,
        day_count=term_sheet.day_count,
        precision_mode=PrecisionMode.DECIMAL,
        remaining_cashflows=counted_flows,
        is_ex_dividend=is_ex_div,
        provenance={
            "method": "discount_curve_decimal",
            "curve_id": curve.metadata.curve_id,
            "snapshot_id": curve.metadata.snapshot_id or "DIRECT",
            "curve_valuation_date": curve.metadata.valuation_date.isoformat(),
            "settlement_df": str(df_settle),
            "curve_day_count": curve.metadata.day_count.value,
            "interpolation": curve.metadata.interpolation.value,
            "extrapolation": curve.metadata.extrapolation.value,
            "credit_spread": str(spread_dec),
            "calendar_id": calendar.calendar_id if calendar else term_sheet.calendar_id,
        },
    )
