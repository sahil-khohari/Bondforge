"""Institutional Day-Count Convention engine (Phase 2 Part A)."""

from __future__ import annotations

import calendar
from datetime import date
from decimal import Decimal, localcontext
from typing import Any

from bondforge.exceptions import ValidationError
from bondforge.models import CouponFrequency, DayCountConvention

DECIMAL_PRECISION = 28
_DAYS_IN_MONTH = (0, 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


def _days_in_month(year: int, month: int) -> int:
    if month == 2 and calendar.isleap(year):
        return 29
    return _DAYS_IN_MONTH[month]


def is_end_of_month(d: date) -> bool:
    """Return True if `d` is the final calendar day of its month."""
    return d.day == _days_in_month(d.year, d.month)


def add_months(d: date, months: int, preserve_eom: bool = True) -> date:
    """Shift a calendar date by an integer number of months, optionally pinning End-of-Month."""
    total_months = (d.year * 12 + (d.month - 1)) + months
    year, month_zero = divmod(total_months, 12)
    month = month_zero + 1
    last_day = _days_in_month(year, month)
    day = last_day if (preserve_eom and is_end_of_month(d)) else min(d.day, last_day)
    return date(year, month, day)


def _resolve_convention(convention: DayCountConvention | str) -> DayCountConvention:
    if isinstance(convention, DayCountConvention):
        return convention
    if isinstance(convention, str):
        try:
            return DayCountConvention(convention)
        except ValueError as exc:
            raise ValidationError(f"Unsupported day-count convention: {convention!r}") from exc
    raise ValidationError(f"Unsupported day-count convention type: {type(convention).__name__}")


def _dcf_act_365f(start_date: date, end_date: date) -> Decimal:
    return Decimal((end_date - start_date).days) / Decimal("365")


def _dcf_act_360(start_date: date, end_date: date) -> Decimal:
    return Decimal((end_date - start_date).days) / Decimal("360")


def _dcf_act_act_isda(start_date: date, end_date: date) -> Decimal:
    total = Decimal("0")
    for year in range(start_date.year, end_date.year + 1):
        year_start = max(start_date, date(year, 1, 1))
        year_end = min(end_date, date(year + 1, 1, 1))
        if year_end > year_start:
            denom = Decimal("366") if calendar.isleap(year) else Decimal("365")
            total += Decimal((year_end - year_start).days) / denom
    return total


def _extract_frequency(reference_parameters: dict[str, Any]) -> int:
    freq_raw = reference_parameters.get("frequency")
    if freq_raw is None:
        raise ValidationError("ACT/ACT_ICMA requires explicit 'frequency' parameter")
    freq_val = freq_raw.value if isinstance(freq_raw, CouponFrequency) else int(freq_raw)
    if freq_val <= 0 or 12 % freq_val != 0:
        raise ValidationError(
            f"ACT/ACT_ICMA requires positive periodic frequency dividing 12, got {freq_raw!r}"
        )
    return freq_val


def _dcf_act_act_icma(
    start_date: date,
    end_date: date,
    reference_parameters: dict[str, Any],
) -> Decimal:
    freq = _extract_frequency(reference_parameters)
    ref_start = reference_parameters.get("ref_start")
    ref_end = reference_parameters.get("ref_end")
    if not isinstance(ref_start, date) or not isinstance(ref_end, date):
        raise ValidationError("ACT/ACT_ICMA requires explicit date parameters 'ref_start' and 'ref_end'")
    if ref_end <= ref_start:
        raise ValidationError(
            f"ACT/ACT_ICMA requires ref_end ({ref_end}) > ref_start ({ref_start})"
        )

    m_dec = Decimal(freq)
    if ref_start <= start_date and end_date <= ref_end:
        return Decimal((end_date - start_date).days) / (m_dec * Decimal((ref_end - ref_start).days))

    # Multi-period or long-stub ICMA Rule 251 quasi-period decomposition
    step_months = 12 // freq
    preserve_eom = bool(
        reference_parameters.get(
            "end_of_month", is_end_of_month(ref_start) and is_end_of_month(ref_end)
        )
    )

    quasi_periods: list[tuple[date, date]] = [(ref_start, ref_end)]

    # Walk backward if start_date precedes ref_start
    curr_end = ref_start
    step_back = 1
    while curr_end > start_date:
        prev_start = add_months(ref_start, -step_back * step_months, preserve_eom=preserve_eom)
        quasi_periods.append((prev_start, curr_end))
        curr_end = prev_start
        step_back += 1

    # Walk forward if end_date follows ref_end
    curr_start = ref_end
    step_fwd = 1
    while curr_start < end_date:
        next_end = add_months(ref_end, step_fwd * step_months, preserve_eom=preserve_eom)
        quasi_periods.append((curr_start, next_end))
        curr_start = next_end
        step_fwd += 1

    total = Decimal("0")
    for q_start, q_end in quasi_periods:
        ov_start = max(start_date, q_start)
        ov_end = min(end_date, q_end)
        if ov_end > ov_start:
            period_days = Decimal((q_end - q_start).days)
            total += Decimal((ov_end - ov_start).days) / (m_dec * period_days)
    return total


def _dcf_thirty_360_us(start_date: date, end_date: date) -> Decimal:
    d1 = start_date.day
    d2 = end_date.day
    start_feb_eom = start_date.month == 2 and is_end_of_month(start_date)
    end_feb_eom = end_date.month == 2 and is_end_of_month(end_date)

    if start_feb_eom and end_feb_eom:
        d2 = 30
    if start_feb_eom:
        d1 = 30
    if d2 == 31 and d1 in (30, 31):
        d2 = 30
    if d1 == 31:
        d1 = 30

    numerator = (
        360 * (end_date.year - start_date.year)
        + 30 * (end_date.month - start_date.month)
        + (d2 - d1)
    )
    return Decimal(numerator) / Decimal("360")


def _dcf_thirty_e_360(start_date: date, end_date: date) -> Decimal:
    d1 = min(start_date.day, 30)
    d2 = min(end_date.day, 30)
    numerator = (
        360 * (end_date.year - start_date.year)
        + 30 * (end_date.month - start_date.month)
        + (d2 - d1)
    )
    return Decimal(numerator) / Decimal("360")


def _dcf_thirty_e_360_isda(
    start_date: date,
    end_date: date,
    reference_parameters: dict[str, Any],
) -> Decimal:
    maturity_date = reference_parameters.get("maturity_date")
    is_maturity = bool(reference_parameters.get("is_maturity", False))
    if maturity_date is not None and end_date == maturity_date:
        is_maturity = True

    d1 = start_date.day
    d2 = end_date.day
    if d1 == 31 or (start_date.month == 2 and is_end_of_month(start_date)):
        d1 = 30
    if d2 == 31 or (end_date.month == 2 and is_end_of_month(end_date) and not is_maturity):
        d2 = 30

    numerator = (
        360 * (end_date.year - start_date.year)
        + 30 * (end_date.month - start_date.month)
        + (d2 - d1)
    )
    return Decimal(numerator) / Decimal("360")


def year_fraction(
    start_date: date,
    end_date: date,
    convention: DayCountConvention | str,
    **reference_parameters: Any,
) -> Decimal:
    """Compute exact year fraction DCF(start_date, end_date) under an institutional convention.

    Raises ValidationError on invalid date order, unsupported conventions, or missing
    ACT/ACT_ICMA reference parameters (never silently substitutes conventions).
    """
    conv = _resolve_convention(convention)
    if end_date < start_date:
        raise ValidationError(f"end_date ({end_date}) cannot precede start_date ({start_date})")

    # Validate ICMA parameters eagerly even for zero-length intervals
    if conv == DayCountConvention.ACT_ACT_ICMA:
        _extract_frequency(reference_parameters)
        ref_start = reference_parameters.get("ref_start")
        ref_end = reference_parameters.get("ref_end")
        if not isinstance(ref_start, date) or not isinstance(ref_end, date) or ref_end <= ref_start:
            raise ValidationError("ACT/ACT_ICMA requires valid date parameters 'ref_start' < 'ref_end'")

    if end_date == start_date:
        return Decimal("0")

    with localcontext() as ctx:
        ctx.prec = DECIMAL_PRECISION
        if conv == DayCountConvention.ACT_365F:
            return _dcf_act_365f(start_date, end_date)
        if conv == DayCountConvention.ACT_360:
            return _dcf_act_360(start_date, end_date)
        if conv == DayCountConvention.ACT_ACT_ISDA:
            return _dcf_act_act_isda(start_date, end_date)
        if conv == DayCountConvention.ACT_ACT_ICMA:
            return _dcf_act_act_icma(start_date, end_date, reference_parameters)
        if conv == DayCountConvention.THIRTY_360_US:
            return _dcf_thirty_360_us(start_date, end_date)
        if conv == DayCountConvention.THIRTY_E_360:
            return _dcf_thirty_e_360(start_date, end_date)
        if conv == DayCountConvention.THIRTY_E_360_ISDA:
            return _dcf_thirty_e_360_isda(start_date, end_date, reference_parameters)

    raise ValidationError(f"Unsupported day-count convention: {conv!r}")
