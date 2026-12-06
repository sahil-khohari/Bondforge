"""Independent reference, normalization, convention, and concurrency tests for curve-based pricing."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
import math

import pytest

from bondforge.exceptions import ValidationError
from bondforge.models import (
    BondTermSheet,
    CompoundingConvention,
    CouponFrequency,
    CouponType,
    DayCountConvention,
)
from bondforge.pricing import price_from_curve, price_from_yield
from bondforge.yield_curve import (
    CurveConstructionConfig,
    ExtrapolationPolicy,
    InterpolationMethod,
    build_curve_from_zero_rates,
)


def _flat_curve(
    rate: Decimal,
    *,
    val_date: date = date(2026, 1, 15),
    currency: str = "INR",
    day_count: DayCountConvention = DayCountConvention.ACT_365F,
    compounding: CompoundingConvention = CompoundingConvention.CONTINUOUS,
    compounding_frequency: int | None = None,
    extrapolation: ExtrapolationPolicy = ExtrapolationPolicy.FLAT_FORWARD,
):
    cfg = CurveConstructionConfig(
        curve_id="FLAT-CURVE",
        currency=currency,
        valuation_date=val_date,
        day_count=day_count,
        compounding=compounding,
        compounding_frequency=compounding_frequency,
        interpolation=InterpolationMethod.LOG_LINEAR_DF,
        extrapolation=extrapolation,
    )
    return build_curve_from_zero_rates(
        [
            (date(2027, 1, 15), rate),
            (date(2031, 1, 15), rate),
        ],
        cfg,
    )


def test_curve_pricing_matches_independent_manual_pv_and_flat_ytm_equivalence() -> None:
    val_date = date(2026, 1, 15)
    bond = BondTermSheet(
        bond_id="CORP-2Y-ANNUAL",
        face_value=Decimal("100"),
        issue_date=val_date,
        maturity_date=date(2028, 1, 15),
        coupon_type=CouponType.FIXED,
        coupon_rate=Decimal("0.08"),
        frequency=CouponFrequency.ANNUAL,
        day_count=DayCountConvention.ACT_365F,
    )
    # Upward-sloping continuous zero curve: 1Y=6%, 2Y=8%
    # Year fractions from 2026-01-15: 2027-01-15 = 365/365=1.0; 2028-01-15 = 730/365=2.0
    curve = build_curve_from_zero_rates(
        [(date(2027, 1, 15), Decimal("0.06")), (date(2028, 1, 15), Decimal("0.08"))],
        CurveConstructionConfig(
            curve_id="SLOPING-INR",
            currency="INR",
            valuation_date=val_date,
            day_count=DayCountConvention.ACT_365F,
            compounding=CompoundingConvention.CONTINUOUS,
        ),
    )
    res = price_from_curve(bond, val_date, curve)
    expected_pv = 8.0 * math.exp(-0.06 * 1.0) + 108.0 * math.exp(-0.08 * 2.0)
    assert res.ytm is None  # Curve pricing must never pretend to be a flat YTM
    assert res.accrued_interest == Decimal("0")
    assert abs(float(res.dirty_price) - expected_pv) < 1e-12
    assert res.clean_price == res.dirty_price

    # Flat continuous curve == continuous flat-YTM valuation parity
    flat_c = _flat_curve(Decimal("0.075"), val_date=val_date, day_count=DayCountConvention.ACT_365F)
    res_curve = price_from_curve(bond, val_date, flat_c)
    res_ytm = price_from_yield(
        bond,
        val_date,
        Decimal("0.075"),
        compounding=CompoundingConvention.CONTINUOUS,
        use_street_convention=False,
    )
    assert abs(res_curve.dirty_price - res_ytm.dirty_price) < Decimal("1e-12")


def test_forward_settlement_normalization_from_valuation_date() -> None:
    # Curve valuation date 2026-01-15, settlement date 2026-07-15 (181 days later)
    val_date = date(2026, 1, 15)
    settle_date = date(2026, 7, 15)
    bond = BondTermSheet(
        bond_id="FWD-SETTLE-ZCB",
        face_value=Decimal("1000"),
        issue_date=val_date,
        maturity_date=date(2027, 7, 15),
        coupon_type=CouponType.ZERO_COUPON,
        frequency=CouponFrequency.AT_MATURITY,
        day_count=DayCountConvention.ACT_365F,
    )
    # Flat 6% continuous zero curve: DF(val->settle) = exp(-0.06 * 181/365)
    # DF(val->mat) = exp(-0.06 * 546/365) -> normalized DF(settle->mat) = exp(-0.06 * 365/365)
    curve = _flat_curve(Decimal("0.06"), val_date=val_date, day_count=DayCountConvention.ACT_365F)
    res = price_from_curve(bond, settle_date, curve)
    expected = Decimal(str(1000.0 * math.exp(-0.06 * (365.0 / 365.0))))
    assert abs(res.dirty_price - expected) < Decimal("1e-10")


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
    "dcc",
    [
        DayCountConvention.ACT_365F,
        DayCountConvention.ACT_360,
        DayCountConvention.ACT_ACT_ISDA,
        DayCountConvention.THIRTY_360_US,
    ],
)
def test_curve_pricing_across_frequencies_and_day_counts(
    freq: CouponFrequency, dcc: DayCountConvention
) -> None:
    val_date = date(2026, 1, 15)
    settle_date = date(2026, 3, 20)
    bond = BondTermSheet(
        bond_id=f"MULTI-{freq.name}-{dcc.name}",
        issue_date=val_date,
        maturity_date=date(2028, 1, 15),
        coupon_rate=Decimal("0.08"),
        frequency=freq,
        day_count=dcc,
    )
    curve = _flat_curve(Decimal("0.07"), val_date=val_date)
    res = price_from_curve(bond, settle_date, curve)
    assert res.dirty_price > Decimal("0")
    assert res.accrued_interest > Decimal("0")
    assert abs((res.dirty_price - res.clean_price) - res.accrued_interest) < Decimal("1e-24")


def test_curve_pricing_ex_dividend_and_validation_guards() -> None:
    val_date = date(2026, 1, 15)
    bond = BondTermSheet(
        bond_id="EXDIV-CURVE",
        issue_date=val_date,
        maturity_date=date(2027, 1, 15),
        coupon_rate=Decimal("0.08"),
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.ACT_365F,
        ex_dividend_days=7,
    )
    curve = _flat_curve(Decimal("0.07"), val_date=val_date)

    cum_res = price_from_curve(bond, date(2026, 7, 7), curve)
    ex_res = price_from_curve(bond, date(2026, 7, 8), curve)
    assert cum_res.is_ex_dividend is False
    assert ex_res.is_ex_dividend is True
    assert ex_res.accrued_interest < Decimal("0")
    assert ex_res.dirty_price < cum_res.dirty_price - Decimal("3.5")
    assert abs(ex_res.clean_price - cum_res.clean_price) < Decimal("0.05")

    # Maturing bond rejected on maturity date
    with pytest.raises(ValidationError):
        price_from_curve(bond, date(2027, 1, 15), curve)

    # Settlement before valuation_date rejected
    with pytest.raises(ValidationError):
        price_from_curve(bond, date(2026, 1, 14), curve)

    # Currency mismatch rejected
    usd_curve = _flat_curve(Decimal("0.05"), val_date=val_date, currency="USD")
    with pytest.raises(ValidationError):
        price_from_curve(bond, val_date, usd_curve)


def test_concurrent_curve_pricing_determinism() -> None:
    val_date = date(2026, 1, 15)
    bond = BondTermSheet(
        bond_id="CONC-CURVE",
        issue_date=val_date,
        maturity_date=date(2030, 1, 15),
        coupon_rate=Decimal("0.075"),
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.ACT_ACT_ICMA,
    )
    curve = _flat_curve(Decimal("0.07"), val_date=val_date)

    def task(_: int) -> tuple[Decimal, Decimal, Decimal]:
        r = price_from_curve(bond, date(2026, 4, 15), curve, credit_spread=Decimal("0.005"))
        return (r.dirty_price, r.clean_price, r.accrued_interest)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(task, range(32)))

    assert all(item == results[0] for item in results)
