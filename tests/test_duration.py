"""Independent mathematical and finite-difference verification tests for Macaulay & Modified duration."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from bondforge.analytics import compute_duration
from bondforge.exceptions import ValidationError
from bondforge.models import (
    BondTermSheet,
    CompoundingConvention,
    CouponFrequency,
    CouponType,
    DayCountConvention,
    StubRule,
)
from bondforge.pricing import price_from_yield


def test_zero_coupon_duration_matches_exact_time_to_maturity() -> None:
    zcb = BondTermSheet(
        bond_id="ZCB-5Y",
        face_value=Decimal("1000"),
        issue_date=date(2026, 1, 1),
        maturity_date=date(2031, 1, 1),
        coupon_type=CouponType.ZERO_COUPON,
        frequency=CouponFrequency.AT_MATURITY,
        day_count=DayCountConvention.ACT_365F,
    )
    settle = date(2026, 1, 1)
    # 2026-01-01 -> 2031-01-01 has 1826 days (2028 is leap)
    expected_t = Decimal("1826") / Decimal("365")

    dur_ann = compute_duration(
        zcb, settle, Decimal("0.06"), compounding=CompoundingConvention.PERIODIC, compounding_frequency=1
    )
    assert abs(dur_ann.macaulay_duration - expected_t) < Decimal("1e-20")
    assert abs(dur_ann.modified_duration - (expected_t / Decimal("1.06"))) < Decimal("1e-20")

    # Continuous compounding: D_mod MUST equal D_M (not D_M / (1 + y/m))
    dur_cont = compute_duration(zcb, settle, Decimal("0.06"), compounding=CompoundingConvention.CONTINUOUS)
    assert abs(dur_cont.macaulay_duration - expected_t) < Decimal("1e-20")
    assert dur_cont.modified_duration == dur_cont.macaulay_duration


@pytest.mark.parametrize(
    "freq",
    [
        CouponFrequency.ANNUAL,
        CouponFrequency.SEMI_ANNUAL,
        CouponFrequency.QUARTERLY,
        CouponFrequency.MONTHLY,
    ],
)
@pytest.mark.parametrize(
    "compounding",
    [CompoundingConvention.PERIODIC, CompoundingConvention.CONTINUOUS],
)
@pytest.mark.parametrize("ytm", [Decimal("-0.01"), Decimal("0.0"), Decimal("0.075")])
def test_analytic_modified_duration_matches_central_finite_difference(
    freq: CouponFrequency,
    compounding: CompoundingConvention,
    ytm: Decimal,
) -> None:
    bond = BondTermSheet(
        bond_id=f"DUR-{freq.name}",
        issue_date=date(2026, 1, 15),
        maturity_date=date(2030, 1, 15),
        coupon_rate=Decimal("0.08"),
        frequency=freq,
        day_count=DayCountConvention.THIRTY_360_US,
    )
    settle = date(2026, 4, 10)
    res = compute_duration(bond, settle, ytm, compounding=compounding)

    h = Decimal("1e-6")
    p_down = price_from_yield(bond, settle, ytm - h, compounding=compounding).dirty_price
    p_up = price_from_yield(bond, settle, ytm + h, compounding=compounding).dirty_price
    fd_mod_dur = (p_down - p_up) / (Decimal("2") * res.dirty_price * h)

    assert res.macaulay_duration > Decimal("0")
    assert abs(res.modified_duration - fd_mod_dur) < Decimal("1e-8")


def test_irregular_stub_schedule_duration_and_invalid_domain_rejection() -> None:
    stub_bond = BondTermSheet(
        bond_id="STUB-DUR",
        issue_date=date(2026, 3, 1),
        maturity_date=date(2029, 1, 15),
        coupon_rate=Decimal("0.07"),
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.ACT_ACT_ICMA,
        stub_rule=StubRule.BACKWARD,
    )
    settle = date(2026, 5, 1)
    y = Decimal("0.065")
    res = compute_duration(stub_bond, settle, y)
    h = Decimal("1e-6")
    p_down = price_from_yield(stub_bond, settle, y - h).dirty_price
    p_up = price_from_yield(stub_bond, settle, y + h).dirty_price
    fd_mod = (p_down - p_up) / (Decimal("2") * res.dirty_price * h)
    assert abs(res.modified_duration - fd_mod) < Decimal("1e-8")

    with pytest.raises(ValidationError):
        compute_duration(stub_bond, settle, Decimal("-2.0"))
