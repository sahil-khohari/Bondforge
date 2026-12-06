"""Yield analytics (YTM, YTC, YTP, YTW, ambiguity guards) and unified bundle tests."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from bondforge.analytics import analyze_bond, analyze_yields
from bondforge.exceptions import ConvergenceError, ValidationError
from bondforge.models import (
    AmortizationEntry,
    BondTermSheet,
    CouponFrequency,
    CouponType,
    DayCountConvention,
    OptionEvent,
    PriceQuoteType,
)


def _callable_bond() -> BondTermSheet:
    return BondTermSheet(
        bond_id="CALL-5Y",
        face_value=Decimal("100"),
        issue_date=date(2026, 1, 15),
        maturity_date=date(2031, 1, 15),
        coupon_type=CouponType.FIXED,
        coupon_rate=Decimal("0.08"),
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.THIRTY_360_US,
        call_put_schedule=(
            OptionEvent(
                exercise_date=date(2028, 1, 15),
                exercise_price=Decimal("102"),
                option_type="CALL",
            ),
            OptionEvent(
                exercise_date=date(2029, 1, 15),
                exercise_price=Decimal("101"),
                option_type="CALL",
            ),
        ),
    )


def test_ytm_ytc_ytw_on_premium_and_discount_callable_bonds() -> None:
    bond = _callable_bond()
    settle = date(2026, 1, 15)

    # Premium price 106 -> YTM < 8%, early calls at 102 / 101 yield even lower => YTW = YTC < YTM
    prem = analyze_yields(bond, settle, Decimal("106"), quote_type=PriceQuoteType.CLEAN)
    assert prem.ytc is not None and prem.ytw is not None
    assert prem.ytp is None
    assert prem.ytc < prem.ytm
    assert prem.ytw == prem.ytc
    assert prem.worst_event_type == "CALL"

    # Deep discount price 90 -> YTM > 8%, early redemption at 102 boosts YTC > YTM => YTW = YTM
    disc = analyze_yields(bond, settle, Decimal("90"), quote_type=PriceQuoteType.CLEAN)
    assert disc.ytc is not None and disc.ytw is not None
    assert disc.ytc > disc.ytm
    assert disc.ytw == disc.ytm
    assert disc.worst_event_type == "MATURITY"


def test_yield_to_put_and_off_cycle_call_stub_exercise() -> None:
    putable = BondTermSheet(
        bond_id="PUT-4Y",
        face_value=Decimal("100"),
        issue_date=date(2026, 1, 15),
        maturity_date=date(2030, 1, 15),
        coupon_rate=Decimal("0.06"),
        frequency=CouponFrequency.ANNUAL,
        day_count=DayCountConvention.THIRTY_360_US,
        call_put_schedule=(
            OptionEvent(
                exercise_date=date(2028, 1, 15),
                exercise_price=Decimal("100"),
                option_type="PUT",
            ),
        ),
    )
    # Discount price 94 -> putting early at par (100) gives higher yield than holding to maturity
    res = analyze_yields(putable, date(2026, 1, 15), Decimal("94"))
    assert res.ytp is not None and res.ytc is None
    assert res.ytp > res.ytm

    # Off-cycle call date strictly inside coupon period (2027-07-15 on annual bond)
    off_cycle = BondTermSheet(
        bond_id="OFF-CYCLE-CALL",
        face_value=Decimal("100"),
        issue_date=date(2026, 1, 15),
        maturity_date=date(2030, 1, 15),
        coupon_rate=Decimal("0.08"),
        frequency=CouponFrequency.ANNUAL,
        day_count=DayCountConvention.ACT_365F,
        call_put_schedule=(
            OptionEvent(
                exercise_date=date(2027, 7, 15),
                exercise_price=Decimal("101"),
                option_type="CALL",
            ),
        ),
    )
    off_res = analyze_yields(off_cycle, date(2026, 1, 15), Decimal("104"))
    assert off_res.ytc is not None and off_res.ytw is not None


def test_ambiguous_exercise_configurations_and_non_convergence_fail_explicitly() -> None:
    settle = date(2026, 1, 15)

    # Simultaneous CALL + PUT schedule -> ambiguous YTW rejected
    both_opts = BondTermSheet(
        bond_id="BOTH-CALL-PUT",
        issue_date=settle,
        maturity_date=date(2030, 1, 15),
        coupon_rate=Decimal("0.07"),
        call_put_schedule=(
            OptionEvent(exercise_date=date(2028, 1, 15), exercise_price=Decimal("102"), option_type="CALL"),
            OptionEvent(exercise_date=date(2029, 1, 15), exercise_price=Decimal("100"), option_type="PUT"),
        ),
    )
    with pytest.raises(ValidationError):
        analyze_yields(both_opts, settle, Decimal("100"))

    # Amortizing + Call -> ambiguous partial principal exercise rejected
    amort_call = BondTermSheet(
        bond_id="AMORT-CALL",
        issue_date=settle,
        maturity_date=date(2028, 1, 15),
        coupon_rate=Decimal("0.08"),
        frequency=CouponFrequency.ANNUAL,
        amortization_schedule=(
            AmortizationEntry(payment_date=date(2027, 1, 15), principal_amount=Decimal("50")),
            AmortizationEntry(payment_date=date(2028, 1, 15), principal_amount=Decimal("50")),
        ),
        call_put_schedule=(
            OptionEvent(exercise_date=date(2027, 1, 15), exercise_price=Decimal("101"), option_type="CALL"),
        ),
    )
    with pytest.raises(ValidationError):
        analyze_yields(amort_call, settle, Decimal("100"))

    # Non-convergence on unachievable extreme price
    plain = BondTermSheet(
        bond_id="PLAIN-2Y",
        issue_date=settle,
        maturity_date=date(2028, 1, 15),
        coupon_rate=Decimal("0.08"),
    )
    with pytest.raises(ConvergenceError):
        analyze_yields(plain, settle, Decimal("1e100"), quote_type=PriceQuoteType.DIRTY)


def test_analyze_bond_unified_bundle_consistency() -> None:
    bond = BondTermSheet(
        bond_id="BUNDLE-3Y",
        issue_date=date(2026, 1, 15),
        maturity_date=date(2029, 1, 15),
        coupon_rate=Decimal("0.075"),
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.THIRTY_360_US,
    )
    bundle = analyze_bond(bond, date(2026, 4, 15), Decimal("0.08"))
    assert bundle.dirty_price == bundle.duration.dirty_price
    assert bundle.dirty_price == bundle.convexity.dirty_price
    assert bundle.dirty_price == bundle.risk_measures.dirty_price
    assert bundle.dirty_price == bundle.sensitivity.base_dirty_price
    assert len(bundle.sensitivity.scenarios) == 7
