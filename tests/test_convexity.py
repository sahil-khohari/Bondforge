"""Independent closed-form and finite-difference verification tests for bond convexity."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from bondforge.analytics import compute_convexity
from bondforge.models import (
    BondTermSheet,
    CompoundingConvention,
    CouponFrequency,
    CouponType,
    DayCountConvention,
)
from bondforge.pricing import price_from_yield


def test_zero_coupon_convexity_closed_form_periodic_and_continuous() -> None:
    zcb = BondTermSheet(
        bond_id="ZCB-CONV-4Y",
        face_value=Decimal("100"),
        issue_date=date(2026, 1, 1),
        maturity_date=date(2030, 1, 1),
        coupon_type=CouponType.ZERO_COUPON,
        frequency=CouponFrequency.AT_MATURITY,
        day_count=DayCountConvention.THIRTY_360_US,
    )
    settle = date(2026, 1, 1)
    # Exact 4.0 years under 30/360
    t = Decimal("4")
    y = Decimal("0.06")

    # Semi-annual compounding (m=2): C = t * (t + 1/m) / (1 + y/m)^2
    res_sa = compute_convexity(
        zcb, settle, y, compounding=CompoundingConvention.PERIODIC, compounding_frequency=2
    )
    expected_sa = t * (t + Decimal("0.5")) / (Decimal("1.03") ** 2)
    assert abs(res_sa.convexity - expected_sa) < Decimal("1e-20")

    # Continuous compounding: C = t^2
    res_cont = compute_convexity(zcb, settle, y, compounding=CompoundingConvention.CONTINUOUS)
    assert abs(res_cont.convexity - (t ** 2)) < Decimal("1e-20")


@pytest.mark.parametrize("maturity_year", [2028, 2031, 2046])
@pytest.mark.parametrize("compounding", [CompoundingConvention.PERIODIC, CompoundingConvention.CONTINUOUS])
def test_coupon_bond_convexity_matches_second_finite_difference(
    maturity_year: int,
    compounding: CompoundingConvention,
) -> None:
    bond = BondTermSheet(
        bond_id=f"CONV-{maturity_year}",
        issue_date=date(2026, 1, 15),
        maturity_date=date(maturity_year, 1, 15),
        coupon_rate=Decimal("0.075"),
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.ACT_365F,
    )
    settle = date(2026, 4, 20)
    y = Decimal("0.0825")
    res = compute_convexity(bond, settle, y, compounding=compounding)

    h = Decimal("1e-5")
    p0 = res.dirty_price
    p_down = price_from_yield(bond, settle, y - h, compounding=compounding).dirty_price
    p_up = price_from_yield(bond, settle, y + h, compounding=compounding).dirty_price
    fd_conv = (p_down + p_up - Decimal("2") * p0) / (p0 * (h ** 2))

    assert res.convexity > Decimal("0")
    assert abs(res.convexity - fd_conv) < Decimal("1e-5")
