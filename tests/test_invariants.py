"""Comprehensive Phase 6 financial system invariants across pricing, schedules, curves, risk, and API."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings, strategies as st

from bondforge.analytics import (
    analyze_yield_sensitivity,
    compute_convexity,
    compute_duration,
    compute_dv01_pv01,
)
from bondforge.api import create_app
from bondforge.config import AppSettings
from bondforge.models import (
    AmortizationEntry,
    BondTermSheet,
    CompoundingConvention,
    CouponFrequency,
    CouponType,
    DayCountConvention,
    PriceQuoteType,
)
from bondforge.pricing import price_from_curve, price_from_yield, solve_ytm
from bondforge.schedules import generate_schedule
from bondforge.yield_curve import (
    CurveConstructionConfig,
    ExtrapolationPolicy,
    InterpolationMethod,
    build_curve_from_zero_rates,
    discount_factor_to_zero_rate,
    zero_rate_to_discount_factor,
)


@given(
    coupon=st.decimals(min_value="0.0", max_value="0.18", places=4),
    ytm=st.decimals(min_value="-0.02", max_value="0.25", places=4),
    freq=st.sampled_from([CouponFrequency.ANNUAL, CouponFrequency.SEMI_ANNUAL, CouponFrequency.QUARTERLY]),
    dcc=st.sampled_from([DayCountConvention.THIRTY_360_US, DayCountConvention.ACT_365F, DayCountConvention.ACT_ACT_ICMA]),
    settle_offset=st.integers(min_value=0, max_value=300),
)
@settings(max_examples=40)
def test_invariant_pricing_cashflow_and_risk_consistency(
    coupon: Decimal,
    ytm: Decimal,
    freq: CouponFrequency,
    dcc: DayCountConvention,
    settle_offset: int,
) -> None:
    issue = date(2026, 1, 15)
    maturity = date(2030, 1, 15)
    settle = issue + timedelta(days=settle_offset)
    bond = BondTermSheet(
        bond_id="INV-PROP",
        face_value=Decimal("100"),
        issue_date=issue,
        maturity_date=maturity,
        coupon_type=CouponType.FIXED,
        coupon_rate=coupon,
        frequency=freq,
        day_count=dcc,
    )

    # Cash-flow invariants
    sched = generate_schedule(bond)
    for i, cf in enumerate(sched.cashflows):
        assert cf.accrual_start < cf.accrual_end
        assert cf.unadjusted_payment_date is not None
        if i > 0:
            assert sched.cashflows[i - 1].accrual_end == cf.accrual_start
            assert sched.cashflows[i - 1].payment_date <= cf.payment_date
    assert sum(cf.principal_amount for cf in sched.cashflows) == bond.face_value

    # Pricing invariants: determinism + clean/dirty parity + YTM round-trip
    p1 = price_from_yield(bond, settle, ytm)
    p2 = price_from_yield(bond, settle, ytm)
    assert p1 == p2
    assert abs((p1.dirty_price - p1.clean_price) - p1.accrued_interest) < Decimal("1e-24")

    solved = solve_ytm(bond, settle, p1.clean_price, quote_type=PriceQuoteType.CLEAN)
    assert solved.ytm is not None
    assert abs(solved.ytm - ytm) < Decimal("1e-10")

    # Risk invariants (only non-negative bullet cash flows -> positive duration & convexity)
    dur = compute_duration(bond, settle, ytm)
    conv = compute_convexity(bond, settle, ytm)
    dv01 = compute_dv01_pv01(bond, settle, ytm)
    assert dur.macaulay_duration > Decimal("0")
    assert conv.convexity > Decimal("0")
    assert abs(dv01.dv01_analytic - dv01.dv01_central_bump) < Decimal("1e-5")

    h = Decimal("1e-5")
    p_d = price_from_yield(bond, settle, ytm - h).dirty_price
    p_u = price_from_yield(bond, settle, ytm + h).dirty_price
    fd_mod = (p_d - p_u) / (Decimal("2") * p1.dirty_price * h)
    assert abs(dur.modified_duration - fd_mod) < Decimal("1e-7")

    # Sensitivity reproducibility
    s1 = analyze_yield_sensitivity(bond, settle, ytm)
    s2 = analyze_yield_sensitivity(bond, settle, ytm)
    assert s1 == s2


def test_invariant_yield_curve_conversions_and_negative_rates() -> None:
    val = date(2026, 1, 15)
    # Negative zero rates must remain valid when allow_negative_rates=True
    curve = build_curve_from_zero_rates(
        [(date(2027, 1, 15), Decimal("-0.004")), (date(2030, 1, 15), Decimal("0.015"))],
        CurveConstructionConfig(
            curve_id="INV-CURVE",
            currency="INR",
            valuation_date=val,
            day_count=DayCountConvention.ACT_365F,
            compounding=CompoundingConvention.CONTINUOUS,
            interpolation=InterpolationMethod.LOG_LINEAR_DF,
            extrapolation=ExtrapolationPolicy.NONE,
            allow_negative_rates=True,
        ),
    )
    for dt in (date(2027, 1, 15), date(2028, 6, 15), date(2030, 1, 15)):
        df = curve.discount_factor(dt)
        assert df > Decimal("0")
        z = curve.zero_rate(dt)
        t = Decimal((dt - val).days) / Decimal("365")
        df_rt = zero_rate_to_discount_factor(z, t, CompoundingConvention.CONTINUOUS)
        assert abs(df_rt - df) < Decimal("1e-22")
        z_rt = discount_factor_to_zero_rate(df, t, CompoundingConvention.CONTINUOUS)
        assert abs(z_rt - z) < Decimal("1e-22")

    # Extrapolation NONE must reject out-of-range dates
    with pytest.raises(Exception):
        curve.discount_factor(date(2032, 1, 15))


def test_invariant_amortizing_principal_and_api_parity() -> None:
    bond = BondTermSheet(
        bond_id="INV-AMORT",
        face_value=Decimal("100"),
        issue_date=date(2026, 1, 15),
        maturity_date=date(2029, 1, 15),
        coupon_rate=Decimal("0.085"),
        frequency=CouponFrequency.ANNUAL,
        day_count=DayCountConvention.ACT_365F,
        amortization_schedule=(
            AmortizationEntry(payment_date=date(2027, 1, 15), principal_amount=Decimal("25")),
            AmortizationEntry(payment_date=date(2028, 1, 15), principal_amount=Decimal("25")),
            AmortizationEntry(payment_date=date(2029, 1, 15), principal_amount=Decimal("50")),
        ),
    )
    sched = generate_schedule(bond)
    assert sum(cf.principal_amount for cf in sched.cashflows) == Decimal("100")

    client = TestClient(create_app(AppSettings.from_env()))
    api_res = client.post(
        "/api/v1/bonds/price",
        json={
            "term_sheet": bond.model_dump(mode="json"),
            "settlement_date": "2026-04-15",
            "pricing_method": "YTM",
            "ytm": "0.0825",
        },
    )
    direct = price_from_yield(bond, date(2026, 4, 15), Decimal("0.0825"))
    assert api_res.status_code == 200
    assert Decimal(api_res.json()["dirty_price"]) == direct.dirty_price
    assert Decimal(api_res.json()["clean_price"]) == direct.clean_price
