"""DV01/PV01, yield-shock matrix, and curve-based effective duration/convexity tests."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from bondforge.analytics import (
    analyze_yield_sensitivity,
    compute_curve_effective_risk,
    compute_dv01_pv01,
)
from bondforge.exceptions import ValidationError
from bondforge.models import (
    BondTermSheet,
    CompoundingConvention,
    CouponFrequency,
    DayCountConvention,
)
from bondforge.pricing import price_from_yield
from bondforge.yield_curve import (
    CurveConstructionConfig,
    ExtrapolationPolicy,
    InterpolationMethod,
    build_curve_from_zero_rates,
)


def _sample_bond() -> BondTermSheet:
    return BondTermSheet(
        bond_id="RISK-5Y",
        face_value=Decimal("1000"),
        issue_date=date(2026, 1, 15),
        maturity_date=date(2031, 1, 15),
        coupon_rate=Decimal("0.08"),
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.ACT_365F,
    )


def test_dv01_and_pv01_analytic_vs_central_bump_parity() -> None:
    bond = _sample_bond()
    settle = date(2026, 3, 10)
    y = Decimal("0.075")
    risk = compute_dv01_pv01(bond, settle, y)

    # Independent central bump with h = 0.0001
    h = Decimal("0.0001")
    p_down = price_from_yield(bond, settle, y - h).dirty_price
    p_up = price_from_yield(bond, settle, y + h).dirty_price
    expected_bump = (p_down - p_up) / Decimal("2")

    assert risk.dv01_analytic > Decimal("0")
    assert abs(risk.dv01_central_bump - expected_bump) < Decimal("1e-12")
    assert risk.pv01 == risk.dv01_central_bump
    # For 1 bp, analytic DV01 agrees closely with central bump (error is O(h^3))
    assert abs(risk.dv01_analytic - risk.dv01_central_bump) < Decimal("1e-5")


def test_configurable_yield_shock_matrix_convexity_improves_accuracy() -> None:
    bond = _sample_bond()
    settle = date(2026, 1, 15)
    shocks = (-150, -50, 0, 50, 150)
    sens = analyze_yield_sensitivity(bond, settle, Decimal("0.08"), shock_bps_list=shocks)

    assert [int(s.shock_bps) for s in sens.scenarios] == list(shocks)
    base_scen = sens.scenarios[2]
    assert base_scen.exact_price_change == Decimal("0")

    # For large +/-150 bp shocks, duration+convexity Taylor error must be strictly smaller than duration-only error
    for sc in (sens.scenarios[0], sens.scenarios[-1]):
        assert abs(sc.duration_convexity_approx_error) < abs(sc.duration_approx_error)

    with pytest.raises(ValidationError):
        analyze_yield_sensitivity(bond, settle, Decimal("0.08"), shock_bps_list=())


def test_curve_based_effective_duration_and_convexity_with_settlement_normalization() -> None:
    val_date = date(2026, 1, 15)
    settle = date(2026, 4, 15)  # Forward settlement after curve valuation date
    bond = BondTermSheet(
        bond_id="CURVE-RISK-4Y",
        face_value=Decimal("100"),
        issue_date=val_date,
        maturity_date=date(2030, 1, 15),
        coupon_rate=Decimal("0.075"),
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.ACT_365F,
    )
    # Upward-sloping continuous zero curve
    curve = build_curve_from_zero_rates(
        [
            (date(2027, 1, 15), Decimal("0.065")),
            (date(2029, 1, 15), Decimal("0.072")),
            (date(2031, 1, 15), Decimal("0.078")),
        ],
        CurveConstructionConfig(
            curve_id="INR-RISK-CURVE",
            currency="INR",
            valuation_date=val_date,
            day_count=DayCountConvention.ACT_365F,
            compounding=CompoundingConvention.CONTINUOUS,
            interpolation=InterpolationMethod.LOG_LINEAR_DF,
            extrapolation=ExtrapolationPolicy.FLAT_FORWARD,
        ),
    )

    eff = compute_curve_effective_risk(bond, settle, curve, bump_bps=Decimal("10"))
    assert eff.effective_duration > Decimal("0")
    assert eff.effective_convexity > Decimal("0")
    assert eff.dv01 > Decimal("0")
    assert eff.pv01 == eff.dv01
    assert eff.bumped_down_price > eff.base_dirty_price > eff.bumped_up_price
    assert eff.methodology == "parallel_zero_curve_bump"
