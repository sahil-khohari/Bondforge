"""Advanced Cash-Flow Schedule Generator supporting stubs, conventions, step-ups, FRNs, amortization, ex-coupon, and option metadata."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, localcontext
from typing import Mapping

from bondforge.calendars import (
    HolidayCalendar,
    adjust_date,
    resolve_calendar,
    shift_business_days,
)
from bondforge.conventions import DECIMAL_PRECISION, add_months, year_fraction
from bondforge.exceptions import ValidationError
from bondforge.models import (
    BondSchedule,
    BondTermSheet,
    CashFlow,
    CouponFrequency,
    CouponType,
    ScheduledOptionEvent,
    StubRule,
)


def _generate_unadjusted_boundaries(term_sheet: BondTermSheet) -> list[date]:
    """Build strictly increasing unadjusted accrual boundary dates from issue to maturity."""
    if (
        term_sheet.coupon_type == CouponType.ZERO_COUPON
        or term_sheet.frequency == CouponFrequency.AT_MATURITY
    ):
        return [term_sheet.issue_date, term_sheet.maturity_date]

    step_months = 12 // term_sheet.frequency.value
    eom = term_sheet.end_of_month

    body_start = term_sheet.first_coupon_date or term_sheet.issue_date
    body_end = term_sheet.penultimate_coupon_date or term_sheet.maturity_date

    middle_dates: list[date] = []
    if body_start < body_end:
        if term_sheet.stub_rule == StubRule.BACKWARD:
            middle_dates = [body_end]
            k = 1
            while True:
                prev_d = add_months(body_end, -k * step_months, preserve_eom=eom)
                if prev_d <= body_start:
                    if body_start != middle_dates[-1]:
                        middle_dates.append(body_start)
                    break
                middle_dates.append(prev_d)
                k += 1
            middle_dates.reverse()
        else:
            middle_dates = [body_start]
            k = 1
            while True:
                next_d = add_months(body_start, k * step_months, preserve_eom=eom)
                if next_d >= body_end:
                    if body_end != middle_dates[-1]:
                        middle_dates.append(body_end)
                    break
                middle_dates.append(next_d)
                k += 1
    elif body_start == body_end:
        middle_dates = [body_start]

    raw = [term_sheet.issue_date, *middle_dates, term_sheet.maturity_date]
    deduped: list[date] = []
    for d in raw:
        if not deduped or d > deduped[-1]:
            deduped.append(d)
    return deduped


def _infer_reference_period(
    period_start: date,
    period_end: date,
    idx: int,
    total_periods: int,
    step_months: int | None,
    eom: bool,
    stub_rule: StubRule,
) -> tuple[date, date, bool]:
    """Determine (ref_start, ref_end, is_stub) for a coupon period."""
    if step_months is None:
        return period_start, period_end, False

    expected_back = add_months(period_end, -step_months, preserve_eom=eom)
    expected_fwd = add_months(period_start, step_months, preserve_eom=eom)
    if period_start == expected_back or period_end == expected_fwd:
        return period_start, period_end, False

    if idx == 0 and total_periods > 1:
        return expected_back, period_end, True
    if idx == total_periods - 1 and total_periods > 1:
        return period_start, expected_fwd, True
    if stub_rule == StubRule.BACKWARD:
        return expected_back, period_end, True
    return period_start, expected_fwd, True


def _active_step_rate(term_sheet: BondTermSheet, dt: date) -> Decimal:
    rate = term_sheet.coupon_rate
    for step in term_sheet.step_schedule:
        if step.effective_date <= dt:
            rate = step.coupon_rate
        else:
            break
    return rate


def _compute_step_up_coupon(
    term_sheet: BondTermSheet,
    accrual_start: date,
    accrual_end: date,
    ref_start: date,
    ref_end: date,
    remaining_principal: Decimal,
    full_dcf: Decimal,
) -> tuple[Decimal, Decimal]:
    """Compute step-up coupon amount and effective period rate, splitting intra-period steps."""
    cut_points = [accrual_start]
    for step in term_sheet.step_schedule:
        if accrual_start < step.effective_date < accrual_end:
            cut_points.append(step.effective_date)
    cut_points.append(accrual_end)

    if len(cut_points) == 2:
        rate = _active_step_rate(term_sheet, accrual_start)
        return remaining_principal * rate * full_dcf, rate

    freq_param = term_sheet.frequency if term_sheet.frequency != CouponFrequency.AT_MATURITY else None
    total_coupon = Decimal("0")
    for k in range(len(cut_points) - 1):
        sub_s = cut_points[k]
        sub_e = cut_points[k + 1]
        sub_rate = _active_step_rate(term_sheet, sub_s)
        sub_dcf = year_fraction(
            sub_s,
            sub_e,
            term_sheet.day_count,
            frequency=freq_param,
            ref_start=ref_start,
            ref_end=ref_end,
            end_of_month=term_sheet.end_of_month,
            maturity_date=term_sheet.maturity_date,
        )
        total_coupon += remaining_principal * sub_rate * sub_dcf

    eff_rate = (
        total_coupon / (remaining_principal * full_dcf)
        if remaining_principal > Decimal("0") and full_dcf > Decimal("0")
        else Decimal("0")
    )
    return total_coupon, eff_rate


def _resolve_floating_rate(
    term_sheet: BondTermSheet,
    accrual_start: date,
    calendar: HolidayCalendar,
    fixings: Mapping[date, Decimal] | None,
) -> tuple[Decimal, date, Decimal]:
    """Resolve floating coupon rate from external fixing observations with spread, floor, and cap."""
    fixing_date = shift_business_days(accrual_start, -term_sheet.fixing_lag_days, calendar)
    if fixings is not None:
        if fixing_date not in fixings:
            raise ValidationError(
                f"Missing fixing observation for index {term_sheet.floating_index!r} "
                f"on fixing_date {fixing_date}"
            )
        index_rate = fixings[fixing_date]
    elif term_sheet.floating_index_rate is not None:
        index_rate = term_sheet.floating_index_rate
    else:
        raise ValidationError(
            f"FLOATING bond {term_sheet.bond_id!r} requires explicit fixings mapping "
            f"for fixing_date {fixing_date} (no speculative forecasting permitted)"
        )

    eff_rate = index_rate + term_sheet.spread
    if term_sheet.floor_rate is not None:
        eff_rate = max(eff_rate, term_sheet.floor_rate)
    if term_sheet.cap_rate is not None:
        eff_rate = min(eff_rate, term_sheet.cap_rate)
    return eff_rate, fixing_date, index_rate


def generate_schedule(
    term_sheet: BondTermSheet,
    *,
    calendar: HolidayCalendar | None = None,
    custom_calendars: Mapping[str, HolidayCalendar] | None = None,
    fixings: Mapping[date, Decimal] | None = None,
) -> BondSchedule:
    """Generate a complete deterministic cash-flow and option-event schedule."""
    cal = (
        calendar
        if calendar is not None
        else resolve_calendar(term_sheet.calendar_id, custom_calendars)
    )
    boundaries = _generate_unadjusted_boundaries(term_sheet)
    step_months = (
        None
        if (
            term_sheet.coupon_type == CouponType.ZERO_COUPON
            or term_sheet.frequency == CouponFrequency.AT_MATURITY
        )
        else 12 // term_sheet.frequency.value
    )

    # Inject any mid-period amortization payment dates so principal reduction is exact
    amort_map: dict[date, Decimal] = {}
    for entry in term_sheet.amortization_schedule:
        amort_map[entry.payment_date] = amort_map.get(entry.payment_date, Decimal("0")) + entry.principal_amount

    # Build period definitions (unadj_start, unadj_end, ref_start, ref_end, is_stub)
    raw_periods: list[tuple[date, date, date, date, bool]] = []
    n_base = len(boundaries) - 1
    for idx in range(n_base):
        p_start = boundaries[idx]
        p_end = boundaries[idx + 1]
        ref_start, ref_end, is_stub = _infer_reference_period(
            p_start,
            p_end,
            idx,
            n_base,
            step_months,
            term_sheet.end_of_month,
            term_sheet.stub_rule,
        )
        mid_amort_dates = sorted(d for d in amort_map if p_start < d < p_end)
        if not mid_amort_dates:
            raw_periods.append((p_start, p_end, ref_start, ref_end, is_stub))
        else:
            split_pts = [p_start, *mid_amort_dates, p_end]
            for s_idx in range(len(split_pts) - 1):
                raw_periods.append((split_pts[s_idx], split_pts[s_idx + 1], ref_start, ref_end, True))

    with localcontext() as ctx:
        ctx.prec = DECIMAL_PRECISION
        remaining_principal = term_sheet.face_value
        cashflows: list[CashFlow] = []
        freq_param = (
            term_sheet.frequency if term_sheet.frequency != CouponFrequency.AT_MATURITY else None
        )

        for idx, (unadj_start, unadj_end, ref_start, ref_end, is_stub) in enumerate(raw_periods):
            if remaining_principal < Decimal("0"):
                raise ValidationError("Outstanding principal cannot become negative during schedule generation")

            if term_sheet.adjust_accrual_dates:
                acc_start = (
                    unadj_start
                    if unadj_start == term_sheet.issue_date
                    else adjust_date(unadj_start, term_sheet.business_day_convention, cal)
                )
                acc_end = adjust_date(unadj_end, term_sheet.business_day_convention, cal)
                ref_s_adj = (
                    ref_start
                    if ref_start == unadj_start and unadj_start == term_sheet.issue_date
                    else adjust_date(ref_start, term_sheet.business_day_convention, cal)
                )
                ref_e_adj = adjust_date(ref_end, term_sheet.business_day_convention, cal)
            else:
                acc_start = unadj_start
                acc_end = unadj_end
                ref_s_adj = ref_start
                ref_e_adj = ref_end

            adj_payment_date = adjust_date(unadj_end, term_sheet.business_day_convention, cal)

            accrual_dcf = year_fraction(
                acc_start,
                acc_end,
                term_sheet.day_count,
                frequency=freq_param,
                ref_start=ref_s_adj,
                ref_end=ref_e_adj,
                end_of_month=term_sheet.end_of_month,
                maturity_date=term_sheet.maturity_date,
            )

            fixing_date: date | None = None
            ref_idx_rate: Decimal | None = None

            if term_sheet.coupon_type == CouponType.ZERO_COUPON:
                period_rate = Decimal("0")
                coupon_amt = Decimal("0")
            elif term_sheet.coupon_type == CouponType.FIXED:
                period_rate = term_sheet.coupon_rate
                coupon_amt = remaining_principal * period_rate * accrual_dcf
            elif term_sheet.coupon_type == CouponType.STEP_UP:
                coupon_amt, period_rate = _compute_step_up_coupon(
                    term_sheet,
                    acc_start,
                    acc_end,
                    ref_s_adj,
                    ref_e_adj,
                    remaining_principal,
                    accrual_dcf,
                )
            elif term_sheet.coupon_type == CouponType.FLOATING:
                period_rate, fixing_date, ref_idx_rate = _resolve_floating_rate(
                    term_sheet, acc_start, cal, fixings
                )
                coupon_amt = remaining_principal * period_rate * accrual_dcf
            else:
                raise ValidationError(f"Unsupported coupon_type: {term_sheet.coupon_type!r}")

            if term_sheet.amortization_schedule:
                principal_amt = amort_map.get(unadj_end, Decimal("0"))
            else:
                principal_amt = (
                    term_sheet.face_value if idx == len(raw_periods) - 1 else Decimal("0")
                )

            if principal_amt > remaining_principal + Decimal("1e-9"):
                raise ValidationError(
                    f"Principal repayment ({principal_amt}) on {unadj_end} exceeds remaining principal ({remaining_principal})"
                )

            ex_div_date = (
                shift_business_days(adj_payment_date, -term_sheet.ex_dividend_days, cal)
                if term_sheet.ex_dividend_days > 0
                else None
            )

            cashflows.append(
                CashFlow(
                    accrual_start=acc_start,
                    accrual_end=acc_end,
                    payment_date=adj_payment_date,
                    unadjusted_payment_date=unadj_end,
                    reference_start=ref_s_adj,
                    reference_end=ref_e_adj,
                    accrual_year_fraction=accrual_dcf,
                    coupon_rate=period_rate,
                    coupon_amount=coupon_amt,
                    principal_amount=principal_amt,
                    total_amount=coupon_amt + principal_amt,
                    remaining_principal=remaining_principal,
                    is_stub=is_stub,
                    ex_dividend_date=ex_div_date,
                    fixing_date=fixing_date,
                    reference_index_rate=ref_idx_rate,
                )
            )
            remaining_principal = max(Decimal("0"), remaining_principal - principal_amt)

        if abs(sum((cf.principal_amount for cf in cashflows), Decimal("0")) - term_sheet.face_value) > Decimal("1e-9"):
            raise ValidationError("Generated schedule failed principal conservation invariant")

    option_events = tuple(
        ScheduledOptionEvent(
            option_type=opt.option_type,
            unadjusted_exercise_date=opt.exercise_date,
            adjusted_exercise_date=adjust_date(
                opt.exercise_date, term_sheet.business_day_convention, cal
            ),
            exercise_price=opt.exercise_price,
        )
        for opt in term_sheet.call_put_schedule
    )

    return BondSchedule(
        bond_id=term_sheet.bond_id,
        cashflows=tuple(cashflows),
        option_events=option_events,
        calendar_id=cal.calendar_id,
        stub_rule=term_sheet.stub_rule,
        day_count=term_sheet.day_count,
        provenance={
            "generator": "bondforge.schedules.generate_schedule",
            "calendar_id": cal.calendar_id,
            "business_day_convention": term_sheet.business_day_convention.value,
            "stub_rule": term_sheet.stub_rule.value,
            "adjust_accrual_dates": str(term_sheet.adjust_accrual_dates),
            "option_valuation_note": (
                "Contractual call/put metadata preserved; no stochastic option valuation model applied"
                if option_events
                else "No embedded options"
            ),
        },
    )


def generate_cashflows(
    term_sheet: BondTermSheet,
    *,
    calendar: HolidayCalendar | None = None,
    custom_calendars: Mapping[str, HolidayCalendar] | None = None,
    fixings: Mapping[date, Decimal] | None = None,
) -> tuple[CashFlow, ...]:
    """Convenience wrapper returning the tuple of generated CashFlow objects."""
    return generate_schedule(
        term_sheet,
        calendar=calendar,
        custom_calendars=custom_calendars,
        fixings=fixings,
    ).cashflows
