"""Invariant, structure, and edge-case tests for bondforge.schedules and pricing integration."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from hypothesis import given, strategies as st

from bondforge.calendars import build_calendar
from bondforge.exceptions import ValidationError
from bondforge.models import (
    AmortizationEntry,
    BondTermSheet,
    BusinessDayConvention,
    CouponFrequency,
    CouponType,
    DayCountConvention,
    OptionEvent,
    StepUpCoupon,
    StubRule,
)
from bondforge.pricing import compute_accrued_interest, price_from_yield, solve_ytm
from bondforge.schedules import generate_cashflows, generate_schedule


@pytest.mark.parametrize(
    ("freq", "expected_periods"),
    [
        (CouponFrequency.ANNUAL, 2),
        (CouponFrequency.SEMI_ANNUAL, 4),
        (CouponFrequency.QUARTERLY, 8),
        (CouponFrequency.MONTHLY, 24),
    ],
)
def test_regular_frequencies_and_period_metadata(
    freq: CouponFrequency, expected_periods: int
) -> None:
    bond = BondTermSheet(
        bond_id=f"REG-{freq.name}",
        face_value=Decimal("1000"),
        issue_date=date(2026, 1, 15),
        maturity_date=date(2028, 1, 15),
        coupon_type=CouponType.FIXED,
        coupon_rate=Decimal("0.06"),
        frequency=freq,
        day_count=DayCountConvention.ACT_ACT_ICMA,
    )
    sched = generate_schedule(bond)
    assert len(sched.cashflows) == expected_periods
    for cf in sched.cashflows:
        assert cf.is_stub is False
        assert cf.reference_start is not None and cf.reference_end is not None
        assert cf.accrual_year_fraction == Decimal("1") / Decimal(freq.value)
        assert cf.coupon_amount == Decimal("1000") * Decimal("0.06") / Decimal(freq.value)
    assert sum(cf.principal_amount for cf in sched.cashflows) == Decimal("1000")


def test_eom_and_leap_year_schedule_preservation() -> None:
    # Feb 29, 2024 leap-year issue -> semi-annual EOM -> Aug 31, Feb 28, Aug 31, Feb 29, 2028
    bond = BondTermSheet(
        bond_id="EOM-LEAP",
        issue_date=date(2024, 2, 29),
        maturity_date=date(2028, 2, 29),
        coupon_type=CouponType.FIXED,
        coupon_rate=Decimal("0.07"),
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.THIRTY_360_US,
        end_of_month=True,
    )
    flows = generate_cashflows(bond)
    expected_ends = [
        date(2024, 8, 31),
        date(2025, 2, 28),
        date(2025, 8, 31),
        date(2026, 2, 28),
        date(2026, 8, 31),
        date(2027, 2, 28),
        date(2027, 8, 31),
        date(2028, 2, 29),
    ]
    assert [cf.accrual_end for cf in flows] == expected_ends
    assert all(not cf.is_stub for cf in flows)


def test_short_and_long_front_and_back_stubs() -> None:
    # 1. Short front stub (implicit backward)
    short_front = BondTermSheet(
        bond_id="SHORT-FRONT",
        issue_date=date(2026, 3, 1),
        maturity_date=date(2027, 7, 15),
        coupon_rate=Decimal("0.08"),
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.ACT_ACT_ICMA,
        stub_rule=StubRule.BACKWARD,
    )
    sf_flows = generate_cashflows(short_front)
    assert sf_flows[0].is_stub is True
    assert (sf_flows[0].accrual_start, sf_flows[0].accrual_end) == (date(2026, 3, 1), date(2026, 7, 15))
    assert (sf_flows[0].reference_start, sf_flows[0].reference_end) == (
        date(2026, 1, 15),
        date(2026, 7, 15),
    )

    # 2. Long front stub (8 months: 2025-11-15 to 2026-07-15)
    long_front = BondTermSheet(
        bond_id="LONG-FRONT",
        issue_date=date(2025, 11, 15),
        first_coupon_date=date(2026, 7, 15),
        maturity_date=date(2027, 7, 15),
        coupon_rate=Decimal("0.08"),
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.ACT_ACT_ICMA,
    )
    lf_flows = generate_cashflows(long_front)
    assert lf_flows[0].is_stub is True
    assert lf_flows[0].accrual_year_fraction > Decimal("0.5")
    assert lf_flows[1].is_stub is False

    # 3. Short final stub (forward generation)
    short_back = BondTermSheet(
        bond_id="SHORT-BACK",
        issue_date=date(2026, 1, 15),
        maturity_date=date(2027, 10, 15),
        coupon_rate=Decimal("0.08"),
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.ACT_ACT_ICMA,
        stub_rule=StubRule.FORWARD,
    )
    sb_flows = generate_cashflows(short_back)
    assert sb_flows[-1].is_stub is True
    assert (sb_flows[-1].accrual_start, sb_flows[-1].accrual_end) == (
        date(2027, 7, 15),
        date(2027, 10, 15),
    )
    assert (sb_flows[-1].reference_start, sb_flows[-1].reference_end) == (
        date(2027, 7, 15),
        date(2028, 1, 15),
    )

    # 4. Long final stub (9 months: 2027-01-15 to 2027-10-15)
    long_back = BondTermSheet(
        bond_id="LONG-BACK",
        issue_date=date(2026, 1, 15),
        penultimate_coupon_date=date(2027, 1, 15),
        maturity_date=date(2027, 10, 15),
        coupon_rate=Decimal("0.08"),
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.ACT_ACT_ICMA,
    )
    lb_flows = generate_cashflows(long_back)
    assert lb_flows[-1].is_stub is True
    assert lb_flows[-1].accrual_year_fraction > Decimal("0.5")


def test_payment_date_adjustment_preserves_unadjusted_accrual_dates() -> None:
    # 2026-08-15 is a Saturday -> Modified Following rolls to Monday 2026-08-17
    cal = build_calendar("MKT", holidays=[])
    bond = BondTermSheet(
        bond_id="ADJ-PAY",
        issue_date=date(2026, 2, 15),
        maturity_date=date(2027, 2, 15),
        coupon_rate=Decimal("0.06"),
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.THIRTY_360_US,
        business_day_convention=BusinessDayConvention.MODIFIED_FOLLOWING,
        calendar_id="MKT",
        adjust_accrual_dates=False,
    )
    flows = generate_cashflows(bond, calendar=cal)
    assert flows[0].accrual_end == date(2026, 8, 15)
    assert flows[0].unadjusted_payment_date == date(2026, 8, 15)
    assert flows[0].adjusted_payment_date == date(2026, 8, 17)
    assert flows[0].coupon_amount == Decimal("3")


def test_step_up_coupon_across_and_inside_accrual_periods() -> None:
    bond = BondTermSheet(
        bond_id="STEP-UP-INTRA",
        face_value=Decimal("100"),
        issue_date=date(2026, 1, 1),
        maturity_date=date(2028, 1, 1),
        coupon_type=CouponType.STEP_UP,
        coupon_rate=Decimal("0.06"),
        frequency=CouponFrequency.ANNUAL,
        day_count=DayCountConvention.ACT_365F,
        step_schedule=(
            StepUpCoupon(effective_date=date(2026, 7, 2), coupon_rate=Decimal("0.08")),
            StepUpCoupon(effective_date=date(2027, 1, 1), coupon_rate=Decimal("0.10")),
        ),
    )
    flows = generate_cashflows(bond)
    # Year 1 (2026, 365 days): 182 days at 6% (Jan 1 -> Jul 2) + 183 days at 8% (Jul 2 -> Jan 1)
    expected_y1 = (
        Decimal("100") * Decimal("0.06") * Decimal("182") / Decimal("365")
        + Decimal("100") * Decimal("0.08") * Decimal("183") / Decimal("365")
    )
    assert abs(flows[0].coupon_amount - expected_y1) < Decimal("1e-20")
    assert flows[1].coupon_rate == Decimal("0.10")

    # Mid-period accrued check at 2026-10-01 (182 days at 6% + 91 days at 8%)
    expected_ai = (
        Decimal("100") * Decimal("0.06") * Decimal("182") / Decimal("365")
        + Decimal("100") * Decimal("0.08") * Decimal("91") / Decimal("365")
    )
    ai = compute_accrued_interest(bond, date(2026, 10, 1))
    assert abs(ai - expected_ai) < Decimal("1e-20")


def test_floating_rate_with_external_fixings_floor_cap_and_missing_error() -> None:
    cal = build_calendar("FRN_CAL", holidays=[])
    bond = BondTermSheet(
        bond_id="FRN-2Y",
        face_value=Decimal("100"),
        issue_date=date(2026, 1, 15),
        maturity_date=date(2027, 1, 15),
        coupon_type=CouponType.FLOATING,
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.ACT_360,
        calendar_id="FRN_CAL",
        floating_index="SOFR_PROXY",
        fixing_lag_days=2,
        spread=Decimal("0.015"),
        floor_rate=Decimal("0.04"),
        cap_rate=Decimal("0.08"),
    )
    # 2026-01-15 (Thu) - 2 biz days = 2026-01-13 (Tue)
    # 2026-07-15 (Wed) - 2 biz days = 2026-07-13 (Mon)
    fixings = {
        date(2026, 1, 13): Decimal("0.02"),  # 2% + 1.5% = 3.5% -> floored to 4.0%
        date(2026, 7, 13): Decimal("0.075"),  # 7.5% + 1.5% = 9.0% -> capped at 8.0%
    }
    flows = generate_cashflows(bond, calendar=cal, fixings=fixings)
    assert flows[0].fixing_date == date(2026, 1, 13)
    assert flows[0].coupon_rate == Decimal("0.04")
    assert flows[1].fixing_date == date(2026, 7, 13)
    assert flows[1].coupon_rate == Decimal("0.08")

    # Missing fixing must fail loudly — never invent a fallback rate
    with pytest.raises(ValidationError):
        generate_cashflows(bond, calendar=cal, fixings={date(2026, 1, 13): Decimal("0.02")})


def test_amortizing_bond_principal_conservation_and_coupon_scaling() -> None:
    bond = BondTermSheet(
        bond_id="AMORT-2Y",
        face_value=Decimal("100"),
        issue_date=date(2026, 1, 15),
        maturity_date=date(2028, 1, 15),
        coupon_type=CouponType.FIXED,
        coupon_rate=Decimal("0.08"),
        frequency=CouponFrequency.ANNUAL,
        day_count=DayCountConvention.THIRTY_360_US,
        amortization_schedule=(
            AmortizationEntry(payment_date=date(2027, 1, 15), principal_amount=Decimal("40")),
            AmortizationEntry(payment_date=date(2028, 1, 15), principal_amount=Decimal("60")),
        ),
    )
    flows = generate_cashflows(bond)
    assert len(flows) == 2
    assert flows[0].remaining_principal == Decimal("100")
    assert flows[0].coupon_amount == Decimal("8")
    assert flows[0].principal_amount == Decimal("40")

    assert flows[1].remaining_principal == Decimal("60")
    assert flows[1].coupon_amount == Decimal("4.8")
    assert flows[1].principal_amount == Decimal("60")
    assert sum(cf.principal_amount for cf in flows) == Decimal("100")

    # Round-trip pricing on amortizing schedule
    priced = price_from_yield(bond, date(2026, 7, 15), Decimal("0.09"))
    solved = solve_ytm(bond, date(2026, 7, 15), priced.clean_price)
    assert solved.ytm is not None
    assert abs(solved.ytm - Decimal("0.09")) < Decimal("1e-11")


def test_ex_dividend_entitlement_and_negative_accrued_interest() -> None:
    bond = BondTermSheet(
        bond_id="EX-DIV-BOND",
        face_value=Decimal("100"),
        issue_date=date(2026, 1, 15),
        maturity_date=date(2027, 1, 15),
        coupon_type=CouponType.FIXED,
        coupon_rate=Decimal("0.08"),
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.ACT_365F,
        ex_dividend_days=7,
    )
    flows = generate_cashflows(bond)
    # First coupon on 2026-07-15 -> ex-div starts 2026-07-08
    assert flows[0].ex_dividend_date == date(2026, 7, 8)

    # Just before ex-div (cum-dividend): buyer receives coupon, AI > 0
    cum_res = price_from_yield(bond, date(2026, 7, 7), Decimal("0.08"))
    assert cum_res.is_ex_dividend is False
    assert cum_res.accrued_interest > Decimal("0")

    # Inside ex-div window: buyer forfeits 2026-07-15 coupon, AI < 0, dirty drops by ~coupon, clean stays smooth!
    ex_res = price_from_yield(bond, date(2026, 7, 8), Decimal("0.08"))
    assert ex_res.is_ex_dividend is True
    assert ex_res.accrued_interest < Decimal("0")
    assert ex_res.dirty_price < cum_res.dirty_price - Decimal("3.5")
    assert abs(ex_res.clean_price - cum_res.clean_price) < Decimal("0.05")
    assert abs((ex_res.dirty_price - ex_res.clean_price) - ex_res.accrued_interest) < Decimal("1e-24")

    ex_quant = price_from_yield(bond, date(2026, 7, 8), Decimal("0.08"), quantize_output=True)
    assert ex_quant.dirty_price - ex_quant.clean_price == ex_quant.accrued_interest


def test_mid_period_amortization_splits_accrual_and_conserves_principal() -> None:
    bond = BondTermSheet(
        bond_id="MID-AMORT",
        face_value=Decimal("100"),
        issue_date=date(2026, 1, 1),
        maturity_date=date(2027, 1, 1),
        coupon_type=CouponType.FIXED,
        coupon_rate=Decimal("0.10"),
        frequency=CouponFrequency.ANNUAL,
        day_count=DayCountConvention.ACT_365F,
        amortization_schedule=(
            AmortizationEntry(payment_date=date(2026, 7, 2), principal_amount=Decimal("40")),
            AmortizationEntry(payment_date=date(2027, 1, 1), principal_amount=Decimal("60")),
        ),
    )
    flows = generate_cashflows(bond)
    assert len(flows) == 2
    assert flows[0].accrual_end == date(2026, 7, 2)
    assert flows[0].remaining_principal == Decimal("100")
    assert flows[0].principal_amount == Decimal("40")
    assert flows[1].accrual_start == date(2026, 7, 2)
    assert flows[1].remaining_principal == Decimal("60")
    assert flows[1].principal_amount == Decimal("60")
    assert sum(cf.principal_amount for cf in flows) == Decimal("100")


def test_callable_putable_option_metadata_preserved_in_schedule() -> None:
    cal = build_calendar("OPT_CAL", holidays=[])
    bond = BondTermSheet(
        bond_id="CALLABLE-5Y",
        issue_date=date(2026, 1, 15),
        maturity_date=date(2031, 1, 15),
        coupon_rate=Decimal("0.08"),
        business_day_convention=BusinessDayConvention.FOLLOWING,
        calendar_id="OPT_CAL",
        call_put_schedule=(
            OptionEvent(
                exercise_date=date(2029, 1, 13),  # Saturday -> rolls to Mon Jan 15
                exercise_price=Decimal("102"),
                option_type="CALL",
            ),
            OptionEvent(
                exercise_date=date(2030, 1, 15),
                exercise_price=Decimal("100"),
                option_type="PUT",
            ),
        ),
    )
    sched = generate_schedule(bond, calendar=cal)
    assert len(sched.option_events) == 2
    assert sched.option_events[0].unadjusted_exercise_date == date(2029, 1, 13)
    assert sched.option_events[0].adjusted_exercise_date == date(2029, 1, 15)
    assert sched.option_events[1].option_type == "PUT"
    assert "no stochastic option valuation model" in sched.provenance["option_valuation_note"]


@given(
    freq=st.sampled_from(
        [CouponFrequency.ANNUAL, CouponFrequency.SEMI_ANNUAL, CouponFrequency.QUARTERLY, CouponFrequency.MONTHLY]
    ),
    stub_rule=st.sampled_from([StubRule.BACKWARD, StubRule.FORWARD]),
    eom=st.booleans(),
    issue=st.dates(min_value=date(2020, 1, 1), max_value=date(2025, 12, 31)),
    term_days=st.integers(min_value=400, max_value=2500),
    dcc=st.sampled_from(list(DayCountConvention)),
)
def test_property_schedule_ordering_conservation_and_determinism(
    freq: CouponFrequency,
    stub_rule: StubRule,
    eom: bool,
    issue: date,
    term_days: int,
    dcc: DayCountConvention,
) -> None:
    from datetime import timedelta

    maturity = issue + timedelta(days=term_days)
    bond = BondTermSheet(
        bond_id="PROP-TEST",
        face_value=Decimal("100"),
        issue_date=issue,
        maturity_date=maturity,
        coupon_type=CouponType.FIXED,
        coupon_rate=Decimal("0.075"),
        frequency=freq,
        day_count=dcc,
        stub_rule=stub_rule,
        end_of_month=eom,
    )
    sched1 = generate_schedule(bond)
    sched2 = generate_schedule(bond)
    assert sched1 == sched2

    flows = sched1.cashflows
    assert len(flows) >= 1
    for i, cf in enumerate(flows):
        assert cf.accrual_start < cf.accrual_end
        assert cf.reference_start is not None and cf.reference_end is not None
        assert cf.reference_start < cf.reference_end
        assert cf.accrual_year_fraction is not None and cf.accrual_year_fraction > Decimal("0")
        assert cf.coupon_amount >= Decimal("0")
        if i > 0:
            assert flows[i - 1].accrual_end == cf.accrual_start
            assert flows[i - 1].payment_date <= cf.payment_date
    assert sum(cf.principal_amount for cf in flows) == bond.face_value
