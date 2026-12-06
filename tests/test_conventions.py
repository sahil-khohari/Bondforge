"""Independent reference, edge-case, and Hypothesis invariant tests for conventions and calendars."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from hypothesis import given, strategies as st

from bondforge.calendars import (
    CALENDAR_NONE,
    CALENDAR_WEEKENDS,
    adjust_date,
    build_calendar,
    is_business_day,
    resolve_calendar,
    shift_business_days,
)
from bondforge.conventions import year_fraction
from bondforge.exceptions import ValidationError
from bondforge.models import BusinessDayConvention, CouponFrequency, DayCountConvention


def test_act_365f_and_act_360_independent_references() -> None:
    # 2024 is a leap year: Jan 1, 2024 -> Jan 1, 2025 is 366 calendar days
    d1, d2 = date(2024, 1, 1), date(2025, 1, 1)
    assert year_fraction(d1, d2, DayCountConvention.ACT_365F) == Decimal("366") / Decimal("365")
    assert year_fraction(d1, d2, DayCountConvention.ACT_360) == Decimal("366") / Decimal("360")

    # Dec 31 to Jan 1 = 1 day
    assert year_fraction(date(2023, 12, 31), date(2024, 1, 1), DayCountConvention.ACT_365F) == Decimal("1") / Decimal("365")
    assert year_fraction(date(2024, 12, 31), date(2025, 1, 1), DayCountConvention.ACT_360) == Decimal("1") / Decimal("360")


def test_act_act_isda_leap_year_and_cross_year_transitions() -> None:
    # Exact full leap year = 366/366 = 1
    assert year_fraction(date(2024, 1, 1), date(2025, 1, 1), DayCountConvention.ACT_ACT_ISDA) == Decimal("1")
    # Exact full non-leap year = 365/365 = 1
    assert year_fraction(date(2023, 1, 1), date(2024, 1, 1), DayCountConvention.ACT_ACT_ISDA) == Decimal("1")

    # Cross-year transition: 2023-07-01 to 2024-07-01
    # 2023 days: Jul(31)+Aug(31)+Sep(30)+Oct(31)+Nov(30)+Dec(31) = 184
    # 2024 days: Jan(31)+Feb(29)+Mar(31)+Apr(30)+May(31)+Jun(30) = 182
    expected = Decimal("184") / Decimal("365") + Decimal("182") / Decimal("366")
    actual = year_fraction(date(2023, 7, 1), date(2024, 7, 1), DayCountConvention.ACT_ACT_ISDA)
    assert abs(actual - expected) < Decimal("1e-24")

    # Dec 31 (non-leap) -> Jan 2 (leap): 1/365 + 1/366
    expected_new_year = Decimal("1") / Decimal("365") + Decimal("1") / Decimal("366")
    actual_new_year = year_fraction(date(2023, 12, 31), date(2024, 1, 2), DayCountConvention.ACT_ACT_ISDA)
    assert abs(actual_new_year - expected_new_year) < Decimal("1e-24")


def test_act_act_icma_requires_reference_params_and_computes_exact_periods() -> None:
    # Missing parameters must fail explicitly (no silent fallback)
    with pytest.raises(ValidationError):
        year_fraction(date(2026, 1, 15), date(2026, 4, 15), DayCountConvention.ACT_ACT_ICMA)
    with pytest.raises(ValidationError):
        year_fraction(
            date(2026, 1, 15),
            date(2026, 4, 15),
            DayCountConvention.ACT_ACT_ICMA,
            frequency=2,
        )

    # Regular semi-annual period: 2026-01-15 to 2026-07-15 = 181 days
    # Sub-period 2026-01-15 to 2026-04-15 = 90 days -> 90 / (2 * 181)
    actual = year_fraction(
        date(2026, 1, 15),
        date(2026, 4, 15),
        DayCountConvention.ACT_ACT_ICMA,
        frequency=CouponFrequency.SEMI_ANNUAL,
        ref_start=date(2026, 1, 15),
        ref_end=date(2026, 7, 15),
    )
    assert actual == Decimal("90") / Decimal("362")

    # Full regular period equals exact 1/m regardless of day count in months
    assert year_fraction(
        date(2026, 1, 15),
        date(2026, 7, 15),
        DayCountConvention.ACT_ACT_ICMA,
        frequency=2,
        ref_start=date(2026, 1, 15),
        ref_end=date(2026, 7, 15),
    ) == Decimal("0.5")

    # Long front stub (2025-11-15 to 2026-07-15) anchored to ref [2026-01-15, 2026-07-15]:
    # Prior notional period [2025-07-15, 2026-01-15] has 184 days; overlap 2025-11-15..2026-01-15 = 61 days
    # Total = 61 / (2 * 184) + 181 / (2 * 181) = 61/368 + 0.5
    long_stub = year_fraction(
        date(2025, 11, 15),
        date(2026, 7, 15),
        DayCountConvention.ACT_ACT_ICMA,
        frequency=2,
        ref_start=date(2026, 1, 15),
        ref_end=date(2026, 7, 15),
    )
    expected_long = Decimal("61") / Decimal("368") + Decimal("0.5")
    assert abs(long_stub - expected_long) < Decimal("1e-24")


def test_thirty_360_variants_differ_correctly_on_feb_and_31st() -> None:
    # Case 1: 2025-02-28 (Feb EOM) to 2025-03-31
    # 30/360 US: D1=30 (Feb EOM), D2=30 (31 & D1==30) -> 30/360
    # 30E/360:   D1=28, D2=30 -> 32/360
    # 30E/360 ISDA (not maturity): D1=30 (Feb EOM), D2=30 -> 30/360
    d1, d2 = date(2025, 2, 28), date(2025, 3, 31)
    assert year_fraction(d1, d2, DayCountConvention.THIRTY_360_US) == Decimal("30") / Decimal("360")
    assert year_fraction(d1, d2, DayCountConvention.THIRTY_E_360) == Decimal("32") / Decimal("360")
    assert year_fraction(d1, d2, DayCountConvention.THIRTY_E_360_ISDA) == Decimal("30") / Decimal("360")

    # Case 2: 2026-01-29 to 2026-03-31
    # 30/360 US: D1=29, D2 stays 31 because D1 != 30,31 -> 62/360
    # 30E/360:   D1=29, D2=30 -> 61/360
    d3, d4 = date(2026, 1, 29), date(2026, 3, 31)
    assert year_fraction(d3, d4, DayCountConvention.THIRTY_360_US) == Decimal("62") / Decimal("360")
    assert year_fraction(d3, d4, DayCountConvention.THIRTY_E_360) == Decimal("61") / Decimal("360")

    # Case 3: 30E/360 ISDA leap Feb 29 maturity vs non-maturity
    assert (
        year_fraction(
            date(2024, 2, 1),
            date(2024, 2, 29),
            DayCountConvention.THIRTY_E_360_ISDA,
            is_maturity=False,
        )
        == Decimal("29") / Decimal("360")
    )
    assert (
        year_fraction(
            date(2024, 2, 1),
            date(2024, 2, 29),
            DayCountConvention.THIRTY_E_360_ISDA,
            maturity_date=date(2024, 2, 29),
        )
        == Decimal("28") / Decimal("360")
    )


def test_zero_length_invalid_dates_and_unsupported_conventions() -> None:
    d = date(2026, 6, 15)
    for conv in DayCountConvention:
        if conv == DayCountConvention.ACT_ACT_ICMA:
            val = year_fraction(
                d, d, conv, frequency=2, ref_start=date(2026, 1, 15), ref_end=date(2026, 7, 15)
            )
        else:
            val = year_fraction(d, d, conv)
        assert val == Decimal("0")

    with pytest.raises(ValidationError):
        year_fraction(date(2026, 6, 15), date(2026, 6, 14), DayCountConvention.ACT_365F)

    with pytest.raises(ValidationError):
        year_fraction(date(2026, 1, 1), date(2026, 7, 1), "ACTUAL/364")


def test_holiday_calendar_business_day_adjustments() -> None:
    # Consecutive holidays: Thu Jan 1 + Fri Jan 2 + Sat Jan 3 + Sun Jan 4
    # Plus month-end Jan 30 (holiday) + Jan 31 (Saturday)
    cal = build_calendar(
        "TEST_EXCHANGE",
        holidays=[date(2026, 1, 1), date(2026, 1, 2), date(2026, 1, 30)],
    )
    assert is_business_day(date(2026, 1, 1), cal) is False
    assert is_business_day(date(2026, 1, 5), cal) is True

    # Consecutive holiday roll forward -> Monday Jan 5
    assert adjust_date(date(2026, 1, 1), BusinessDayConvention.FOLLOWING, cal) == date(2026, 1, 5)
    # Roll backward from Jan 1 -> Wednesday Dec 31, 2025
    assert adjust_date(date(2026, 1, 1), BusinessDayConvention.PRECEDING, cal) == date(2025, 12, 31)
    # Unadjusted keeps original holiday date
    assert adjust_date(date(2026, 1, 1), BusinessDayConvention.UNADJUSTED, cal) == date(2026, 1, 1)

    # Month-end Modified Following: Jan 31 (Sat) would roll into Feb 2 -> crosses month -> rolls PRECEDING
    # Since Fri Jan 30 is also a holiday, must skip back to Thu Jan 29
    assert adjust_date(date(2026, 1, 31), BusinessDayConvention.MODIFIED_FOLLOWING, cal) == date(
        2026, 1, 29
    )

    # Business-day shifting across holidays & weekends
    assert shift_business_days(date(2026, 1, 5), -1, cal) == date(2025, 12, 31)
    assert resolve_calendar("NONE") == CALENDAR_NONE
    assert resolve_calendar("WEEKENDS") == CALENDAR_WEEKENDS

    with pytest.raises(ValidationError):
        resolve_calendar("UNKNOWN_MARKET")


@given(
    d1=st.dates(min_value=date(2000, 1, 1), max_value=date(2035, 1, 1)),
    span1=st.integers(min_value=0, max_value=1500),
    span2=st.integers(min_value=0, max_value=1500),
    conv=st.sampled_from(
        [
            DayCountConvention.ACT_365F,
            DayCountConvention.ACT_360,
            DayCountConvention.ACT_ACT_ISDA,
        ]
    ),
)
def test_property_actual_day_counts_are_additive_and_deterministic(
    d1: date, span1: int, span2: int, conv: DayCountConvention
) -> None:
    d2 = d1 + timedelta(days=span1)
    d3 = d2 + timedelta(days=span2)
    f12 = year_fraction(d1, d2, conv)
    f23 = year_fraction(d2, d3, conv)
    f13 = year_fraction(d1, d3, conv)
    assert f12 >= Decimal("0")
    assert f23 >= Decimal("0")
    assert abs((f12 + f23) - f13) < Decimal("1e-24")
    assert year_fraction(d1, d3, conv) == f13
