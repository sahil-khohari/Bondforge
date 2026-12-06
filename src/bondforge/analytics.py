"""Deterministic fixed-income analytics: YTC/YTP/YTW, Macaulay/Modified duration, convexity, DV01/PV01, shock scenarios, and curve effective risk (Phase 4)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, localcontext
from typing import Literal, Mapping, Sequence

from pydantic import BaseModel, ConfigDict, Field

from bondforge.calendars import HolidayCalendar
from bondforge.conventions import DECIMAL_PRECISION, year_fraction
from bondforge.exceptions import ValidationError
from bondforge.models import (
    BondSchedule,
    BondTermSheet,
    CashFlow,
    CompoundingConvention,
    CouponFrequency,
    CouponType,
    DayCountConvention,
    PrecisionMode,
    PriceQuoteType,
    ScheduledOptionEvent,
)
from bondforge.pricing import (
    _build_discount_terms,
    _compute_accrued_and_ex_div,
    _evaluate_pv_decimal,
    _resolve_compounding_frequency,
    price_from_curve,
    price_from_yield,
    solve_ytm,
)
from bondforge.schedules import _compute_step_up_coupon, generate_schedule
from bondforge.yield_curve import (
    CurveConstructionConfig,
    YieldCurve,
    build_curve_from_zero_rates,
)

ONE_BP = Decimal("0.0001")


class YieldExerciseDetail(BaseModel):
    """Yield valuation outcome for a single contractual exercise or maturity horizon."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    option_type: Literal["CALL", "PUT", "MATURITY"]
    exercise_date: date
    redemption_price: Decimal
    yield_value: Decimal
    dirty_price: Decimal
    clean_price: Decimal


class YieldResult(BaseModel):
    """Yield analytics result covering YTM and contractual YTC/YTP/YTW when unambiguous."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    bond_id: str
    valuation_date: date
    settlement_date: date
    methodology: str
    yield_or_curve_ref: str
    compounding: CompoundingConvention
    compounding_frequency: int
    day_count: DayCountConvention
    precision_mode: PrecisionMode
    ytm: Decimal
    ytc: Decimal | None = None
    ytp: Decimal | None = None
    ytw: Decimal | None = None
    worst_event_type: Literal["CALL", "PUT", "MATURITY"] = "MATURITY"
    worst_exercise_date: date | None = None
    exercise_yields: tuple[YieldExerciseDetail, ...] = ()
    assumptions: dict[str, str] = Field(default_factory=dict)


class DurationResult(BaseModel):
    """Macaulay and Modified duration analytics result."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    bond_id: str
    valuation_date: date
    settlement_date: date
    methodology: str
    yield_or_curve_ref: str
    compounding: CompoundingConvention
    compounding_frequency: int | None
    day_count: DayCountConvention
    precision_mode: PrecisionMode
    dirty_price: Decimal
    macaulay_duration: Decimal
    modified_duration: Decimal
    assumptions: dict[str, str] = Field(default_factory=dict)


class ConvexityResult(BaseModel):
    """Analytical bond convexity result."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    bond_id: str
    valuation_date: date
    settlement_date: date
    methodology: str
    yield_or_curve_ref: str
    compounding: CompoundingConvention
    compounding_frequency: int | None
    day_count: DayCountConvention
    precision_mode: PrecisionMode
    dirty_price: Decimal
    convexity: Decimal
    assumptions: dict[str, str] = Field(default_factory=dict)


class RiskMeasureResult(BaseModel):
    """DV01 and PV01 risk measures with explicit sign and quote unit conventions."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    bond_id: str
    valuation_date: date
    settlement_date: date
    methodology: str
    yield_or_curve_ref: str
    compounding: CompoundingConvention
    compounding_frequency: int | None
    day_count: DayCountConvention
    precision_mode: PrecisionMode
    quote_unit: str
    dirty_price: Decimal
    dv01_analytic: Decimal
    dv01_central_bump: Decimal
    pv01: Decimal
    bump_size_bps: Decimal
    assumptions: dict[str, str] = Field(default_factory=dict)


class YieldShockScenario(BaseModel):
    """Single yield-shock scenario comparing exact repricing against Taylor approximations."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    shock_bps: Decimal
    shocked_yield: Decimal
    base_dirty_price: Decimal
    shocked_dirty_price: Decimal
    shocked_clean_price: Decimal
    exact_price_change: Decimal
    exact_pct_change: Decimal
    duration_approx_change: Decimal
    duration_convexity_approx_change: Decimal
    duration_approx_error: Decimal
    duration_convexity_approx_error: Decimal


class SensitivityResult(BaseModel):
    """Configurable multi-scenario price-yield sensitivity analysis."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    bond_id: str
    valuation_date: date
    settlement_date: date
    methodology: str
    yield_or_curve_ref: str
    compounding: CompoundingConvention
    compounding_frequency: int | None
    day_count: DayCountConvention
    precision_mode: PrecisionMode
    base_yield: Decimal
    base_dirty_price: Decimal
    macaulay_duration: Decimal
    modified_duration: Decimal
    convexity: Decimal
    scenarios: tuple[YieldShockScenario, ...]
    assumptions: dict[str, str] = Field(default_factory=dict)


class CurveEffectiveRiskResult(BaseModel):
    """Curve-based parallel-bump effective duration, effective convexity, and DV01/PV01."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    bond_id: str
    valuation_date: date
    settlement_date: date
    methodology: str
    yield_or_curve_ref: str
    compounding: CompoundingConvention
    compounding_frequency: int | None
    day_count: DayCountConvention
    precision_mode: PrecisionMode
    quote_unit: str
    base_dirty_price: Decimal
    base_clean_price: Decimal
    bumped_down_price: Decimal
    bumped_up_price: Decimal
    bump_bps: Decimal
    effective_duration: Decimal
    effective_convexity: Decimal
    dv01: Decimal
    pv01: Decimal
    assumptions: dict[str, str] = Field(default_factory=dict)


class BondAnalyticsResult(BaseModel):
    """Comprehensive flat-yield bond analytics bundle."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    bond_id: str
    valuation_date: date
    settlement_date: date
    methodology: str
    yield_or_curve_ref: str
    compounding: CompoundingConvention
    compounding_frequency: int
    day_count: DayCountConvention
    precision_mode: PrecisionMode
    ytm: Decimal
    dirty_price: Decimal
    clean_price: Decimal
    accrued_interest: Decimal
    duration: DurationResult
    convexity: ConvexityResult
    risk_measures: RiskMeasureResult
    sensitivity: SensitivityResult
    assumptions: dict[str, str] = Field(default_factory=dict)


def _to_decimal(value: Decimal | float | str | int, name: str) -> Decimal:
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise ValidationError(f"{name} must be finite, got {value}")
    return dec


def _build_exercise_schedule(
    term_sheet: BondTermSheet,
    base_schedule: BondSchedule,
    opt: ScheduledOptionEvent,
) -> tuple[CashFlow, ...]:
    """Construct truncated cash-flow schedule up to contractual exercise date."""
    ex_date = opt.unadjusted_exercise_date
    freq_arg = None if term_sheet.frequency == CouponFrequency.AT_MATURITY else term_sheet.frequency
    truncated: list[CashFlow] = []

    for cf in base_schedule.cashflows:
        if cf.accrual_end < ex_date:
            truncated.append(
                CashFlow(
                    accrual_start=cf.accrual_start,
                    accrual_end=cf.accrual_end,
                    payment_date=cf.payment_date,
                    unadjusted_payment_date=cf.unadjusted_payment_date,
                    reference_start=cf.reference_start,
                    reference_end=cf.reference_end,
                    accrual_year_fraction=cf.accrual_year_fraction,
                    coupon_rate=cf.coupon_rate,
                    coupon_amount=cf.coupon_amount,
                    principal_amount=Decimal("0"),
                    total_amount=cf.coupon_amount,
                    remaining_principal=cf.remaining_principal,
                    is_stub=cf.is_stub,
                    ex_dividend_date=cf.ex_dividend_date,
                    fixing_date=cf.fixing_date,
                    reference_index_rate=cf.reference_index_rate,
                )
            )
            continue

        if cf.accrual_end == ex_date:
            truncated.append(
                CashFlow(
                    accrual_start=cf.accrual_start,
                    accrual_end=cf.accrual_end,
                    payment_date=opt.adjusted_exercise_date,
                    unadjusted_payment_date=ex_date,
                    reference_start=cf.reference_start,
                    reference_end=cf.reference_end,
                    accrual_year_fraction=cf.accrual_year_fraction,
                    coupon_rate=cf.coupon_rate,
                    coupon_amount=cf.coupon_amount,
                    principal_amount=opt.exercise_price,
                    total_amount=cf.coupon_amount + opt.exercise_price,
                    remaining_principal=cf.remaining_principal,
                    is_stub=cf.is_stub,
                    ex_dividend_date=cf.ex_dividend_date,
                    fixing_date=cf.fixing_date,
                    reference_index_rate=cf.reference_index_rate,
                )
            )
            break

        # Exercise date falls inside (cf.accrual_start, cf.accrual_end)
        if cf.accrual_start < ex_date < cf.accrual_end:
            ref_s = cf.reference_start or cf.accrual_start
            ref_e = cf.reference_end or cf.accrual_end
            stub_dcf = year_fraction(
                cf.accrual_start,
                ex_date,
                term_sheet.day_count,
                frequency=freq_arg,
                ref_start=ref_s,
                ref_end=ref_e,
                end_of_month=term_sheet.end_of_month,
                maturity_date=ex_date,
            )
            if term_sheet.coupon_type == CouponType.STEP_UP and term_sheet.step_schedule:
                stub_cpn, eff_rate = _compute_step_up_coupon(
                    term_sheet,
                    cf.accrual_start,
                    ex_date,
                    ref_s,
                    ref_e,
                    cf.remaining_principal,
                    stub_dcf,
                )
            else:
                eff_rate = cf.coupon_rate
                stub_cpn = cf.remaining_principal * eff_rate * stub_dcf

            truncated.append(
                CashFlow(
                    accrual_start=cf.accrual_start,
                    accrual_end=ex_date,
                    payment_date=opt.adjusted_exercise_date,
                    unadjusted_payment_date=ex_date,
                    reference_start=ref_s,
                    reference_end=ref_e,
                    accrual_year_fraction=stub_dcf,
                    coupon_rate=eff_rate,
                    coupon_amount=stub_cpn,
                    principal_amount=opt.exercise_price,
                    total_amount=stub_cpn + opt.exercise_price,
                    remaining_principal=cf.remaining_principal,
                    is_stub=True,
                    ex_dividend_date=None,
                    fixing_date=cf.fixing_date,
                    reference_index_rate=cf.reference_index_rate,
                )
            )
            break

    if not truncated:
        raise ValidationError(f"Could not construct truncated exercise schedule for {opt.exercise_date}")
    return tuple(truncated)


def analyze_yields(
    term_sheet: BondTermSheet,
    settlement_date: date,
    target_price: Decimal | float | str,
    *,
    quote_type: PriceQuoteType = PriceQuoteType.CLEAN,
    compounding: CompoundingConvention = CompoundingConvention.PERIODIC,
    compounding_frequency: int | None = None,
    use_street_convention: bool = True,
    calendar: HolidayCalendar | None = None,
    custom_calendars: Mapping[str, HolidayCalendar] | None = None,
    fixings: Mapping[date, Decimal] | None = None,
    valuation_date: date | None = None,
) -> YieldResult:
    """Solve YTM and contractual YTC/YTP/YTW using the existing safeguarded solve_ytm solver."""
    val_date = valuation_date or settlement_date
    comp_freq = _resolve_compounding_frequency(term_sheet, compounding_frequency)
    base_sched = generate_schedule(
        term_sheet,
        calendar=calendar,
        custom_calendars=custom_calendars,
        fixings=fixings,
    )
    ytm_res = solve_ytm(
        term_sheet,
        settlement_date,
        target_price,
        quote_type=quote_type,
        compounding=compounding,
        compounding_frequency=comp_freq,
        use_street_convention=use_street_convention,
        schedule=base_sched.cashflows,
        calendar=calendar,
        custom_calendars=custom_calendars,
        fixings=fixings,
    )
    assert ytm_res.ytm is not None

    future_options = [
        opt
        for opt in base_sched.option_events
        if opt.adjusted_exercise_date > settlement_date
        and opt.unadjusted_exercise_date > settlement_date
    ]

    if future_options and term_sheet.amortization_schedule:
        raise ValidationError(
            "Yield-to-call/put on amortizing bonds is ambiguous without explicit exercise-to-principal reduction rules"
        )

    details: list[YieldExerciseDetail] = [
        YieldExerciseDetail(
            option_type="MATURITY",
            exercise_date=term_sheet.maturity_date,
            redemption_price=term_sheet.face_value,
            yield_value=ytm_res.ytm,
            dirty_price=ytm_res.dirty_price,
            clean_price=ytm_res.clean_price,
        )
    ]

    call_yields: list[YieldExerciseDetail] = []
    put_yields: list[YieldExerciseDetail] = []

    for opt in future_options:
        ex_flows = _build_exercise_schedule(term_sheet, base_sched, opt)
        # Create a matching horizon view without changing contractual day-count/frequency
        ex_ts = term_sheet.model_copy(
            update={
                "maturity_date": opt.adjusted_exercise_date,
                "call_put_schedule": (),
                "step_schedule": tuple(
                    s for s in term_sheet.step_schedule if s.effective_date < opt.adjusted_exercise_date
                ),
            }
        )
        opt_res = solve_ytm(
            ex_ts,
            settlement_date,
            target_price,
            quote_type=quote_type,
            compounding=compounding,
            compounding_frequency=comp_freq,
            use_street_convention=use_street_convention,
            schedule=ex_flows,
            calendar=calendar,
            custom_calendars=custom_calendars,
            fixings=fixings,
        )
        assert opt_res.ytm is not None
        detail = YieldExerciseDetail(
            option_type=opt.option_type,
            exercise_date=opt.adjusted_exercise_date,
            redemption_price=opt.exercise_price,
            yield_value=opt_res.ytm,
            dirty_price=opt_res.dirty_price,
            clean_price=opt_res.clean_price,
        )
        details.append(detail)
        if opt.option_type == "CALL":
            call_yields.append(detail)
        else:
            put_yields.append(detail)

    ytc = min((d.yield_value for d in call_yields), default=None)
    ytp = max((d.yield_value for d in put_yields), default=None)

    ytw: Decimal | None = None
    worst_type: Literal["CALL", "PUT", "MATURITY"] = "MATURITY"
    worst_date: date | None = term_sheet.maturity_date

    if call_yields and put_yields:
        raise ValidationError(
            "Simultaneous CALL and PUT schedules require an explicit exercise-priority lattice; YTW is ambiguous"
        )
    if call_yields:
        worst_candidate = min([details[0], *call_yields], key=lambda d: d.yield_value)
        ytw = worst_candidate.yield_value
        worst_type = worst_candidate.option_type
        worst_date = worst_candidate.exercise_date
    elif put_yields:
        # Pure putable bond: holder can put at par/put price if rates rise, keeping maturity vs put
        best_holder = max([details[0], *put_yields], key=lambda d: d.yield_value)
        ytw = best_holder.yield_value
        worst_type = best_holder.option_type
        worst_date = best_holder.exercise_date

    return YieldResult(
        bond_id=term_sheet.bond_id,
        valuation_date=val_date,
        settlement_date=settlement_date,
        methodology="safeguarded_newton_brent_decimal",
        yield_or_curve_ref=f"market_{quote_type.value.lower()}_price={target_price}",
        compounding=compounding,
        compounding_frequency=comp_freq,
        day_count=term_sheet.day_count,
        precision_mode=PrecisionMode.DECIMAL,
        ytm=ytm_res.ytm,
        ytc=ytc,
        ytp=ytp,
        ytw=ytw,
        worst_event_type=worst_type,
        worst_exercise_date=worst_date,
        exercise_yields=tuple(details),
        assumptions={
            "quote_type": quote_type.value,
            "redemption_assumption": "Contractual exercise_price treated as principal redemption plus accrued coupon to exercise date",
            "option_model": "Deterministic exercise horizon yields only (no stochastic OAS lattice)",
            "street_convention": str(use_street_convention),
        },
    )


def compute_duration(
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
    valuation_date: date | None = None,
) -> DurationResult:
    """Compute exact Macaulay and Modified duration consistent with the pricing discounting engine."""
    y_dec = _to_decimal(ytm, "ytm")
    val_date = valuation_date or settlement_date
    sched = (
        tuple(schedule)
        if schedule is not None
        else generate_schedule(
            term_sheet,
            calendar=calendar,
            custom_calendars=custom_calendars,
            fixings=fixings,
        ).cashflows
    )
    comp_freq = _resolve_compounding_frequency(term_sheet, compounding_frequency)
    _compute_accrued_and_ex_div(term_sheet, settlement_date, sched)
    terms = _build_discount_terms(
        term_sheet, settlement_date, sched, comp_freq, use_street_convention
    )

    with localcontext() as ctx:
        ctx.prec = DECIMAL_PRECISION
        dirty = _evaluate_pv_decimal(terms, y_dec, comp_freq, compounding)
        if dirty <= Decimal("0"):
            raise ValidationError("Duration is undefined when dirty price <= 0")

        weighted_time = Decimal("0")
        if compounding == CompoundingConvention.CONTINUOUS:
            for term in terms:
                pv_i = term.amount * (-y_dec * term.time_years).exp()
                weighted_time += term.time_years * pv_i
            mac_dur = weighted_time / dirty
            mod_dur = mac_dur
            mod_formula = "D_mod = D_M (continuous compounding: dP/dy = -D_M * P)"
        else:
            m_dec = Decimal(comp_freq)
            base = Decimal("1") + (y_dec / m_dec)
            if base <= Decimal("0"):
                raise ValidationError(f"Yield ({y_dec}) violates compounding domain 1 + y/m > 0")
            for term in terms:
                pv_i = term.amount * (base ** (-term.exponent))
                weighted_time += term.time_years * pv_i
            mac_dur = weighted_time / dirty
            mod_dur = mac_dur / base
            mod_formula = f"D_mod = D_M / (1 + y/{comp_freq})"

    return DurationResult(
        bond_id=term_sheet.bond_id,
        valuation_date=val_date,
        settlement_date=settlement_date,
        methodology="analytic_discounted_cashflow_duration",
        yield_or_curve_ref=f"flat_ytm={y_dec}",
        compounding=compounding,
        compounding_frequency=None if compounding == CompoundingConvention.CONTINUOUS else comp_freq,
        day_count=term_sheet.day_count,
        precision_mode=PrecisionMode.DECIMAL,
        dirty_price=dirty,
        macaulay_duration=mac_dur,
        modified_duration=mod_dur,
        assumptions={
            "modified_duration_formula": mod_formula,
            "positive_duration_validity": "Standard positive duration holds when all remaining cash flows >= 0 and PV > 0",
            "street_convention": str(use_street_convention),
        },
    )


def compute_convexity(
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
    valuation_date: date | None = None,
) -> ConvexityResult:
    """Compute exact analytical bond convexity consistent with the pricing discounting engine."""
    y_dec = _to_decimal(ytm, "ytm")
    val_date = valuation_date or settlement_date
    sched = (
        tuple(schedule)
        if schedule is not None
        else generate_schedule(
            term_sheet,
            calendar=calendar,
            custom_calendars=custom_calendars,
            fixings=fixings,
        ).cashflows
    )
    comp_freq = _resolve_compounding_frequency(term_sheet, compounding_frequency)
    _compute_accrued_and_ex_div(term_sheet, settlement_date, sched)
    terms = _build_discount_terms(
        term_sheet, settlement_date, sched, comp_freq, use_street_convention
    )

    with localcontext() as ctx:
        ctx.prec = DECIMAL_PRECISION
        dirty = _evaluate_pv_decimal(terms, y_dec, comp_freq, compounding)
        if dirty <= Decimal("0"):
            raise ValidationError("Convexity is undefined when dirty price <= 0")

        second_deriv_sum = Decimal("0")
        if compounding == CompoundingConvention.CONTINUOUS:
            for term in terms:
                pv_i = term.amount * (-y_dec * term.time_years).exp()
                second_deriv_sum += (term.time_years ** 2) * pv_i
            convexity = second_deriv_sum / dirty
            formula_note = "C = (1/P) * sum(CF_i * t_i^2 * exp(-y*t_i))"
        else:
            m_dec = Decimal(comp_freq)
            base = Decimal("1") + (y_dec / m_dec)
            if base <= Decimal("0"):
                raise ValidationError(f"Yield ({y_dec}) violates compounding domain 1 + y/m > 0")
            inv_m = Decimal("1") / m_dec
            for term in terms:
                # CF_i * t_i * (t_i + 1/m) / (1 + y/m)^(m*t_i + 2)
                pv_i = term.amount * (base ** (-term.exponent))
                second_deriv_sum += term.time_years * (term.time_years + inv_m) * pv_i
            convexity = second_deriv_sum / (dirty * (base ** 2))
            formula_note = "C = (1/P) * sum(CF_i * t_i * (t_i + 1/m) / (1 + y/m)^(m*t_i + 2))"

    return ConvexityResult(
        bond_id=term_sheet.bond_id,
        valuation_date=val_date,
        settlement_date=settlement_date,
        methodology="analytic_second_derivative_convexity",
        yield_or_curve_ref=f"flat_ytm={y_dec}",
        compounding=compounding,
        compounding_frequency=None if compounding == CompoundingConvention.CONTINUOUS else comp_freq,
        day_count=term_sheet.day_count,
        precision_mode=PrecisionMode.DECIMAL,
        dirty_price=dirty,
        convexity=convexity,
        assumptions={
            "convexity_formula": formula_note,
            "street_convention": str(use_street_convention),
        },
    )


def compute_dv01_pv01(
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
    valuation_date: date | None = None,
    bump_bps: Decimal = Decimal("1"),
) -> RiskMeasureResult:
    """Compute analytical DV01, central-bump DV01, and PV01 per bond face_value."""
    y_dec = _to_decimal(ytm, "ytm")
    bump_dec = _to_decimal(bump_bps, "bump_bps")
    if bump_dec <= Decimal("0"):
        raise ValidationError("bump_bps must be strictly positive")

    val_date = valuation_date or settlement_date
    sched = (
        tuple(schedule)
        if schedule is not None
        else generate_schedule(
            term_sheet,
            calendar=calendar,
            custom_calendars=custom_calendars,
            fixings=fixings,
        ).cashflows
    )
    comp_freq = _resolve_compounding_frequency(term_sheet, compounding_frequency)
    dur_res = compute_duration(
        term_sheet,
        settlement_date,
        y_dec,
        compounding=compounding,
        compounding_frequency=comp_freq,
        use_street_convention=use_street_convention,
        schedule=sched,
        calendar=calendar,
        custom_calendars=custom_calendars,
        fixings=fixings,
        valuation_date=val_date,
    )

    h = bump_dec * ONE_BP
    p_down = price_from_yield(
        term_sheet,
        settlement_date,
        y_dec - h,
        compounding=compounding,
        compounding_frequency=comp_freq,
        use_street_convention=use_street_convention,
        schedule=sched,
        calendar=calendar,
        custom_calendars=custom_calendars,
        fixings=fixings,
    ).dirty_price
    p_up = price_from_yield(
        term_sheet,
        settlement_date,
        y_dec + h,
        compounding=compounding,
        compounding_frequency=comp_freq,
        use_street_convention=use_street_convention,
        schedule=sched,
        calendar=calendar,
        custom_calendars=custom_calendars,
        fixings=fixings,
    ).dirty_price

    with localcontext() as ctx:
        ctx.prec = DECIMAL_PRECISION
        dv01_analytic = dur_res.modified_duration * dur_res.dirty_price * ONE_BP
        dv01_central = ((p_down - p_up) / Decimal("2")) / bump_dec

    return RiskMeasureResult(
        bond_id=term_sheet.bond_id,
        valuation_date=val_date,
        settlement_date=settlement_date,
        methodology="analytic_and_central_bump_dv01",
        yield_or_curve_ref=f"flat_ytm={y_dec}",
        compounding=compounding,
        compounding_frequency=None if compounding == CompoundingConvention.CONTINUOUS else comp_freq,
        day_count=term_sheet.day_count,
        precision_mode=PrecisionMode.DECIMAL,
        quote_unit=f"currency_per_bond_face_value ({term_sheet.face_value} {term_sheet.currency})",
        dirty_price=dur_res.dirty_price,
        dv01_analytic=dv01_analytic,
        dv01_central_bump=dv01_central,
        pv01=dv01_central,
        bump_size_bps=bump_dec,
        assumptions={
            "sign_convention": "Positive DV01/PV01 denotes currency price drop for a +1 bp parallel yield increase",
            "pv01_definition": "Under flat yield valuation, PV01 equals central 1 bp parallel-shift DV01",
            "central_bump_formula": "DV01 = (P(y - h) - P(y + h)) / (2 * bump_bps), h = bump_bps * 1e-4",
        },
    )


def analyze_yield_sensitivity(
    term_sheet: BondTermSheet,
    settlement_date: date,
    base_ytm: Decimal | float | str,
    *,
    shock_bps_list: Sequence[Decimal | float | int] = (-100, -50, -25, 0, 25, 50, 100),
    compounding: CompoundingConvention = CompoundingConvention.PERIODIC,
    compounding_frequency: int | None = None,
    use_street_convention: bool = True,
    schedule: Sequence[CashFlow] | None = None,
    calendar: HolidayCalendar | None = None,
    custom_calendars: Mapping[str, HolidayCalendar] | None = None,
    fixings: Mapping[date, Decimal] | None = None,
    valuation_date: date | None = None,
) -> SensitivityResult:
    """Evaluate exact repricing vs. duration and duration+convexity Taylor approximations across yield shocks."""
    if not shock_bps_list:
        raise ValidationError("shock_bps_list cannot be empty")
    y0 = _to_decimal(base_ytm, "base_ytm")
    val_date = valuation_date or settlement_date
    sched = (
        tuple(schedule)
        if schedule is not None
        else generate_schedule(
            term_sheet,
            calendar=calendar,
            custom_calendars=custom_calendars,
            fixings=fixings,
        ).cashflows
    )
    comp_freq = _resolve_compounding_frequency(term_sheet, compounding_frequency)
    dur_res = compute_duration(
        term_sheet,
        settlement_date,
        y0,
        compounding=compounding,
        compounding_frequency=comp_freq,
        use_street_convention=use_street_convention,
        schedule=sched,
        calendar=calendar,
        custom_calendars=custom_calendars,
        fixings=fixings,
        valuation_date=val_date,
    )
    conv_res = compute_convexity(
        term_sheet,
        settlement_date,
        y0,
        compounding=compounding,
        compounding_frequency=comp_freq,
        use_street_convention=use_street_convention,
        schedule=sched,
        calendar=calendar,
        custom_calendars=custom_calendars,
        fixings=fixings,
        valuation_date=val_date,
    )

    p0 = dur_res.dirty_price
    d_mod = dur_res.modified_duration
    conv = conv_res.convexity

    scenarios: list[YieldShockScenario] = []
    with localcontext() as ctx:
        ctx.prec = DECIMAL_PRECISION
        for raw_shock in shock_bps_list:
            bps = _to_decimal(raw_shock, "shock_bps")
            dy = bps * ONE_BP
            y_shocked = y0 + dy
            repriced = price_from_yield(
                term_sheet,
                settlement_date,
                y_shocked,
                compounding=compounding,
                compounding_frequency=comp_freq,
                use_street_convention=use_street_convention,
                schedule=sched,
                calendar=calendar,
                custom_calendars=custom_calendars,
                fixings=fixings,
            )
            exact_chg = repriced.dirty_price - p0
            exact_pct = exact_chg / p0
            dur_est = -d_mod * p0 * dy
            dur_conv_est = (-d_mod * dy + Decimal("0.5") * conv * (dy ** 2)) * p0

            scenarios.append(
                YieldShockScenario(
                    shock_bps=bps,
                    shocked_yield=y_shocked,
                    base_dirty_price=p0,
                    shocked_dirty_price=repriced.dirty_price,
                    shocked_clean_price=repriced.clean_price,
                    exact_price_change=exact_chg,
                    exact_pct_change=exact_pct,
                    duration_approx_change=dur_est,
                    duration_convexity_approx_change=dur_conv_est,
                    duration_approx_error=exact_chg - dur_est,
                    duration_convexity_approx_error=exact_chg - dur_conv_est,
                )
            )

    return SensitivityResult(
        bond_id=term_sheet.bond_id,
        valuation_date=val_date,
        settlement_date=settlement_date,
        methodology="configurable_yield_shock_matrix",
        yield_or_curve_ref=f"flat_ytm={y0}",
        compounding=compounding,
        compounding_frequency=None if compounding == CompoundingConvention.CONTINUOUS else comp_freq,
        day_count=term_sheet.day_count,
        precision_mode=PrecisionMode.DECIMAL,
        base_yield=y0,
        base_dirty_price=p0,
        macaulay_duration=dur_res.macaulay_duration,
        modified_duration=d_mod,
        convexity=conv,
        scenarios=tuple(scenarios),
        assumptions={
            "taylor_expansion": "dP ≈ (-D_mod * dy + 0.5 * Convexity * dy^2) * P0",
            "street_convention": str(use_street_convention),
        },
    )


def _parallel_bump_curve(curve: YieldCurve, shift_rate: Decimal) -> YieldCurve:
    """Shift every zero-rate node in parallel by `shift_rate`, preserving curve conventions."""
    cfg = CurveConstructionConfig(
        curve_id=f"{curve.metadata.curve_id}__shift_{shift_rate}",
        currency=curve.metadata.currency,
        valuation_date=curve.metadata.valuation_date,
        day_count=curve.metadata.day_count,
        compounding=curve.metadata.compounding,
        compounding_frequency=curve.metadata.compounding_frequency,
        interpolation=curve.metadata.interpolation,
        extrapolation=curve.metadata.extrapolation,
        allow_negative_rates=True,
        enforce_monotone_discount=False,
    )
    shifted_nodes = [
        (node.maturity_date, node.zero_rate + shift_rate, node.source_instrument_id)
        for node in curve.nodes
    ]
    return build_curve_from_zero_rates(
        shifted_nodes,
        cfg,
        snapshot_id=curve.metadata.snapshot_id,
        constructed_at=curve.metadata.constructed_at,
    )


def compute_curve_effective_risk(
    term_sheet: BondTermSheet,
    settlement_date: date,
    curve: YieldCurve,
    *,
    bump_bps: Decimal | float | int = Decimal("10"),
    credit_spread: Decimal | float | str = Decimal("0"),
    schedule: Sequence[CashFlow] | None = None,
    calendar: HolidayCalendar | None = None,
    custom_calendars: Mapping[str, HolidayCalendar] | None = None,
    fixings: Mapping[date, Decimal] | None = None,
) -> CurveEffectiveRiskResult:
    """Compute parallel-curve-bump effective duration, effective convexity, and 1 bp DV01/PV01."""
    bump_dec = _to_decimal(bump_bps, "bump_bps")
    if bump_dec <= Decimal("0"):
        raise ValidationError("bump_bps must be strictly positive")

    dy = bump_dec * ONE_BP
    base_res = price_from_curve(
        term_sheet,
        settlement_date,
        curve,
        credit_spread=credit_spread,
        schedule=schedule,
        calendar=calendar,
        custom_calendars=custom_calendars,
        fixings=fixings,
    )
    p0 = base_res.dirty_price
    if p0 <= Decimal("0"):
        raise ValidationError("Curve effective risk undefined when base dirty price <= 0")

    curve_down = _parallel_bump_curve(curve, -dy)
    curve_up = _parallel_bump_curve(curve, dy)
    p_down = price_from_curve(
        term_sheet,
        settlement_date,
        curve_down,
        credit_spread=credit_spread,
        schedule=schedule,
        calendar=calendar,
        custom_calendars=custom_calendars,
        fixings=fixings,
    ).dirty_price
    p_up = price_from_curve(
        term_sheet,
        settlement_date,
        curve_up,
        credit_spread=credit_spread,
        schedule=schedule,
        calendar=calendar,
        custom_calendars=custom_calendars,
        fixings=fixings,
    ).dirty_price

    # Dedicated 1 bp parallel curve bump for exact PV01/DV01
    if bump_dec == Decimal("1"):
        p_1bp_down, p_1bp_up = p_down, p_up
    else:
        p_1bp_down = price_from_curve(
            term_sheet,
            settlement_date,
            _parallel_bump_curve(curve, -ONE_BP),
            credit_spread=credit_spread,
            schedule=schedule,
            calendar=calendar,
            custom_calendars=custom_calendars,
            fixings=fixings,
        ).dirty_price
        p_1bp_up = price_from_curve(
            term_sheet,
            settlement_date,
            _parallel_bump_curve(curve, ONE_BP),
            credit_spread=credit_spread,
            schedule=schedule,
            calendar=calendar,
            custom_calendars=custom_calendars,
            fixings=fixings,
        ).dirty_price

    with localcontext() as ctx:
        ctx.prec = DECIMAL_PRECISION
        d_eff = (p_down - p_up) / (Decimal("2") * p0 * dy)
        c_eff = (p_down + p_up - Decimal("2") * p0) / (p0 * (dy ** 2))
        dv01_1bp = (p_1bp_down - p_1bp_up) / Decimal("2")

    return CurveEffectiveRiskResult(
        bond_id=term_sheet.bond_id,
        valuation_date=curve.metadata.valuation_date,
        settlement_date=settlement_date,
        methodology="parallel_zero_curve_bump",
        yield_or_curve_ref=curve.metadata.curve_id,
        compounding=curve.metadata.compounding,
        compounding_frequency=curve.metadata.compounding_frequency,
        day_count=term_sheet.day_count,
        precision_mode=PrecisionMode.DECIMAL,
        quote_unit=f"currency_per_bond_face_value ({term_sheet.face_value} {term_sheet.currency})",
        base_dirty_price=p0,
        base_clean_price=base_res.clean_price,
        bumped_down_price=p_down,
        bumped_up_price=p_up,
        bump_bps=bump_dec,
        effective_duration=d_eff,
        effective_convexity=c_eff,
        dv01=dv01_1bp,
        pv01=dv01_1bp,
        assumptions={
            "bump_methodology": f"Parallel shift of +/- {bump_dec} bps applied uniformly to all curve zero_rate nodes",
            "shift_scope": "Parallel shift across entire curve (distinct from single-tenor key-rate shifts)",
            "settlement_normalization": "Preserves DF(settlement->payment) normalization on bumped curves",
            "credit_spread": str(credit_spread),
        },
    )


def analyze_bond(
    term_sheet: BondTermSheet,
    settlement_date: date,
    ytm: Decimal | float | str,
    *,
    shock_bps_list: Sequence[Decimal | float | int] = (-100, -50, -25, 0, 25, 50, 100),
    compounding: CompoundingConvention = CompoundingConvention.PERIODIC,
    compounding_frequency: int | None = None,
    use_street_convention: bool = True,
    calendar: HolidayCalendar | None = None,
    custom_calendars: Mapping[str, HolidayCalendar] | None = None,
    fixings: Mapping[date, Decimal] | None = None,
    valuation_date: date | None = None,
) -> BondAnalyticsResult:
    """Run complete flat-yield pricing, duration, convexity, DV01/PV01, and sensitivity suite."""
    y_dec = _to_decimal(ytm, "ytm")
    val_date = valuation_date or settlement_date
    comp_freq = _resolve_compounding_frequency(term_sheet, compounding_frequency)
    sched = generate_schedule(
        term_sheet,
        calendar=calendar,
        custom_calendars=custom_calendars,
        fixings=fixings,
    ).cashflows
    priced = price_from_yield(
        term_sheet,
        settlement_date,
        y_dec,
        compounding=compounding,
        compounding_frequency=comp_freq,
        use_street_convention=use_street_convention,
        schedule=sched,
        calendar=calendar,
        custom_calendars=custom_calendars,
        fixings=fixings,
    )
    dur = compute_duration(
        term_sheet,
        settlement_date,
        y_dec,
        compounding=compounding,
        compounding_frequency=comp_freq,
        use_street_convention=use_street_convention,
        schedule=sched,
        calendar=calendar,
        custom_calendars=custom_calendars,
        fixings=fixings,
        valuation_date=val_date,
    )
    conv = compute_convexity(
        term_sheet,
        settlement_date,
        y_dec,
        compounding=compounding,
        compounding_frequency=comp_freq,
        use_street_convention=use_street_convention,
        schedule=sched,
        calendar=calendar,
        custom_calendars=custom_calendars,
        fixings=fixings,
        valuation_date=val_date,
    )
    risk = compute_dv01_pv01(
        term_sheet,
        settlement_date,
        y_dec,
        compounding=compounding,
        compounding_frequency=comp_freq,
        use_street_convention=use_street_convention,
        schedule=sched,
        calendar=calendar,
        custom_calendars=custom_calendars,
        fixings=fixings,
        valuation_date=val_date,
    )
    sens = analyze_yield_sensitivity(
        term_sheet,
        settlement_date,
        y_dec,
        shock_bps_list=shock_bps_list,
        compounding=compounding,
        compounding_frequency=comp_freq,
        use_street_convention=use_street_convention,
        schedule=sched,
        calendar=calendar,
        custom_calendars=custom_calendars,
        fixings=fixings,
        valuation_date=val_date,
    )
    return BondAnalyticsResult(
        bond_id=term_sheet.bond_id,
        valuation_date=val_date,
        settlement_date=settlement_date,
        methodology="flat_ytm_analytics_suite",
        yield_or_curve_ref=f"flat_ytm={y_dec}",
        compounding=compounding,
        compounding_frequency=comp_freq,
        day_count=term_sheet.day_count,
        precision_mode=PrecisionMode.DECIMAL,
        ytm=y_dec,
        dirty_price=priced.dirty_price,
        clean_price=priced.clean_price,
        accrued_interest=priced.accrued_interest,
        duration=dur,
        convexity=conv,
        risk_measures=risk,
        sensitivity=sens,
        assumptions={
            "street_convention": str(use_street_convention),
            "precision": "28-digit Decimal",
        },
    )
