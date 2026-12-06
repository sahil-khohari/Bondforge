"""Independent reference, interpolation, forward-rate, arbitrage, and invariant tests for yield_curve."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import math

import pytest

from bondforge.exceptions import CurveArbitrageError, ValidationError
from bondforge.market_data import InstrumentType, MarketQuote, QuoteConvention, build_market_snapshot
from bondforge.models import CompoundingConvention, DayCountConvention
from bondforge.yield_curve import (
    CurveConstructionConfig,
    ExtrapolationPolicy,
    ForwardCompounding,
    InterpolationMethod,
    build_curve_from_discount_factors,
    build_curve_from_snapshot,
    build_curve_from_zero_rates,
    convert_discount_curve_to_zero_curve,
    convert_zero_curve_to_discount_curve,
    discount_factor_to_zero_rate,
    zero_rate_to_discount_factor,
)


def _cfg(
    *,
    compounding: CompoundingConvention = CompoundingConvention.CONTINUOUS,
    compounding_frequency: int | None = None,
    interpolation: InterpolationMethod = InterpolationMethod.LOG_LINEAR_DF,
    extrapolation: ExtrapolationPolicy = ExtrapolationPolicy.NONE,
    day_count: DayCountConvention = DayCountConvention.ACT_365F,
    allow_negative_rates: bool = True,
    enforce_monotone_discount: bool = False,
) -> CurveConstructionConfig:
    return CurveConstructionConfig(
        curve_id="INR-TEST-CURVE",
        currency="INR",
        valuation_date=date(2026, 1, 1),
        day_count=day_count,
        compounding=compounding,
        compounding_frequency=compounding_frequency,
        interpolation=interpolation,
        extrapolation=extrapolation,
        allow_negative_rates=allow_negative_rates,
        enforce_monotone_discount=enforce_monotone_discount,
    )


def test_zero_rate_and_discount_factor_conversions_and_roundtrips() -> None:
    t = Decimal("2.5")
    r_cont = Decimal("0.065")
    df_cont = zero_rate_to_discount_factor(r_cont, t, CompoundingConvention.CONTINUOUS)
    expected_cont = Decimal(str(math.exp(-0.065 * 2.5)))
    assert abs(df_cont - expected_cont) < Decimal("1e-15")
    rt_cont = discount_factor_to_zero_rate(df_cont, t, CompoundingConvention.CONTINUOUS)
    assert abs(rt_cont - r_cont) < Decimal("1e-24")

    # Annual (m=1) and Semi-Annual (m=2)
    for freq in (1, 2, 4):
        r_per = Decimal("0.08")
        df_per = zero_rate_to_discount_factor(
            r_per, t, CompoundingConvention.PERIODIC, compounding_frequency=freq
        )
        expected_per = Decimal(str((1.0 + 0.08 / freq) ** (-freq * 2.5)))
        assert abs(df_per - expected_per) < Decimal("1e-14")
        rt_per = discount_factor_to_zero_rate(
            df_per, t, CompoundingConvention.PERIODIC, compounding_frequency=freq
        )
        assert abs(rt_per - r_per) < Decimal("1e-24")

    # Invalid domain rejections
    with pytest.raises(ValidationError):
        zero_rate_to_discount_factor(Decimal("-2.0"), Decimal("1"), CompoundingConvention.PERIODIC, 2)
    with pytest.raises(ValidationError):
        discount_factor_to_zero_rate(Decimal("0"), Decimal("1"), CompoundingConvention.CONTINUOUS)


def test_linear_zero_and_log_linear_df_interpolation_and_exact_nodes() -> None:
    val_date = date(2026, 1, 1)
    d1 = date(2027, 1, 1)  # 365 days -> t=1.0
    d2 = date(2029, 1, 1)  # 2028 is leap -> 366 + 365 = 731 + 365 = 1096 days -> t = 1096/365
    d_mid = date(2028, 1, 1)  # 730 days -> t = 2.0

    # 1. Linear Zero Rate interpolation
    curve_lin = build_curve_from_zero_rates(
        [(d1, Decimal("0.06")), (d2, Decimal("0.09"))],
        _cfg(
            compounding=CompoundingConvention.CONTINUOUS,
            interpolation=InterpolationMethod.LINEAR_ZERO,
        ),
    )
    assert curve_lin.zero_rate(d1) == Decimal("0.06")
    assert curve_lin.zero_rate(d2) == Decimal("0.09")

    t1 = Decimal("1")
    t2 = Decimal("1096") / Decimal("365")
    tm = Decimal("2")
    expected_z_mid = Decimal("0.06") + ((tm - t1) / (t2 - t1)) * Decimal("0.03")
    assert abs(curve_lin.zero_rate(d_mid) - expected_z_mid) < Decimal("1e-24")

    # 2. Log-Linear DF interpolation: ln DF(tm) = linear interp of ln DF(t1) and ln DF(t2)
    curve_log = build_curve_from_discount_factors(
        [(d1, Decimal("0.94")), (d2, Decimal("0.82"))],
        _cfg(interpolation=InterpolationMethod.LOG_LINEAR_DF),
    )
    assert curve_log.discount_factor(val_date) == Decimal("1")
    assert curve_log.discount_factor(d1) == Decimal("0.94")
    expected_ln_df = math.log(0.94) + ((2.0 - 1.0) / (1096.0 / 365.0 - 1.0)) * (
        math.log(0.82) - math.log(0.94)
    )
    assert abs(float(curve_log.discount_factor(d_mid)) - math.exp(expected_ln_df)) < 1e-14


def test_extrapolation_none_vs_flat_forward() -> None:
    d1 = date(2027, 1, 1)  # t1 = 1.0
    d2 = date(2028, 1, 1)  # t2 = 2.0
    d_short = date(2026, 7, 2)  # 182 days < t1
    d_long = date(2030, 1, 1)  # > t2

    curve_none = build_curve_from_zero_rates(
        [(d1, Decimal("0.06")), (d2, Decimal("0.07"))],
        _cfg(extrapolation=ExtrapolationPolicy.NONE),
    )
    with pytest.raises(ValidationError):
        curve_none.discount_factor(d_short)
    with pytest.raises(ValidationError):
        curve_none.discount_factor(d_long)

    curve_ff = build_curve_from_zero_rates(
        [(d1, Decimal("0.06")), (d2, Decimal("0.07"))],
        _cfg(extrapolation=ExtrapolationPolicy.FLAT_FORWARD),
    )
    # Short end: constant forward = 0.06 -> DF(t) = exp(-0.06 * 182/365)
    expected_short_df = math.exp(-0.06 * (182.0 / 365.0))
    assert abs(float(curve_ff.discount_factor(d_short)) - expected_short_df) < 1e-14

    # Long end: last segment forward rate = (0.07*2 - 0.06*1)/(2-1) = 0.08
    # t_long = (d_long - 2026-01-01).days / 365 = 1461 / 365
    dt_long = (1461.0 / 365.0) - 2.0
    expected_long_df = math.exp(-0.07 * 2.0) * math.exp(-0.08 * dt_long)
    assert abs(float(curve_ff.discount_factor(d_long)) - expected_long_df) < 1e-14


def test_forward_rates_simple_periodic_continuous_and_invalid_intervals() -> None:
    d1 = date(2027, 1, 1)  # t1 = 1
    d2 = date(2028, 1, 1)  # t2 = 2
    df1 = Decimal("0.95")
    df2 = Decimal("0.89")
    curve = build_curve_from_discount_factors([(d1, df1), (d2, df2)], _cfg())

    # tau(2027-01-01 -> 2028-01-01) = 365/365 = 1.0 under ACT/365F
    expected_cont = math.log(0.95 / 0.89)
    expected_simple = (0.95 / 0.89) - 1.0
    expected_semi = 2.0 * (((0.95 / 0.89) ** 0.5) - 1.0)

    assert abs(float(curve.forward_rate(d1, d2, forward_compounding=ForwardCompounding.CONTINUOUS)) - expected_cont) < 1e-14
    assert abs(float(curve.forward_rate(d1, d2, forward_compounding=ForwardCompounding.SIMPLE)) - expected_simple) < 1e-14
    assert abs(
        float(
            curve.forward_rate(
                d1, d2, forward_compounding=ForwardCompounding.PERIODIC, compounding_frequency=2
            )
        )
        - expected_semi
    ) < 1e-14

    # Invalid intervals rejected
    with pytest.raises(ValidationError):
        curve.forward_rate(d2, d1)
    with pytest.raises(ValidationError):
        curve.forward_rate(date(2025, 12, 31), d1)


def test_negative_rates_vs_arbitrage_and_node_validation() -> None:
    d1 = date(2027, 1, 1)
    d2 = date(2028, 1, 1)

    # Negative rate => DF > 1 is mathematically valid when allow_negative_rates=True
    neg_curve = build_curve_from_zero_rates(
        [(d1, Decimal("-0.005")), (d2, Decimal("-0.002"))],
        _cfg(allow_negative_rates=True, enforce_monotone_discount=False),
    )
    assert neg_curve.discount_factor(d1) > Decimal("1")

    # Explicitly disallowed negative rate raises CurveArbitrageError
    with pytest.raises(CurveArbitrageError):
        build_curve_from_zero_rates(
            [(d1, Decimal("-0.005"))],
            _cfg(allow_negative_rates=False),
        )

    # Non-monotone DF (negative forward rate) raises CurveArbitrageError when configured
    with pytest.raises(CurveArbitrageError):
        build_curve_from_discount_factors(
            [(d1, Decimal("0.95")), (d2, Decimal("0.96"))],
            _cfg(enforce_monotone_discount=True),
        )

    # Duplicate or out-of-order nodes fail ValidationError
    with pytest.raises(ValidationError):
        build_curve_from_zero_rates([(d1, Decimal("0.05")), (d1, Decimal("0.06"))], _cfg())
    with pytest.raises(ValidationError):
        build_curve_from_zero_rates([(d2, Decimal("0.06")), (d1, Decimal("0.05"))], _cfg())

    # View conversions preserve identical nodes
    zc = neg_curve.to_zero_rate_curve()
    dc = convert_zero_curve_to_discount_curve(zc)
    zc2 = convert_discount_curve_to_zero_curve(dc)
    assert zc2 == zc


def test_snapshot_curve_building_and_unsupported_bootstrap_rejection() -> None:
    as_of = datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)
    snap = build_market_snapshot(
        snapshot_id="DEPO-SNAP",
        as_of=as_of,
        valuation_date=date(2026, 1, 1),
        currency="INR",
        quotes=[
            MarketQuote(
                instrument_id="DEP-6M",
                instrument_type=InstrumentType.DEPOSIT,
                currency="INR",
                observation_date=date(2026, 1, 1),
                observed_at=as_of,
                maturity_date=date(2026, 7, 2),  # 182 days
                quote_convention=QuoteConvention.DEPOSIT_RATE,
                mid_rate=Decimal("0.06"),
                source="FBIL",
            ),
            MarketQuote(
                instrument_id="DEP-1Y",
                instrument_type=InstrumentType.DEPOSIT,
                currency="INR",
                observation_date=date(2026, 1, 1),
                observed_at=as_of,
                maturity_date=date(2027, 1, 1),  # 365 days
                quote_convention=QuoteConvention.DEPOSIT_RATE,
                mid_rate=Decimal("0.065"),
                source="FBIL",
            ),
        ],
    )
    c1 = build_curve_from_snapshot(snap, _cfg())
    c2 = build_curve_from_snapshot(snap, _cfg())
    assert c1 == c2
    # DF(1Y) = 1 / (1 + 0.065 * 1) = 1 / 1.065
    assert abs(c1.discount_factor(date(2027, 1, 1)) - (Decimal("1") / Decimal("1.065"))) < Decimal("1e-24")

    # Unimplemented PAR_YIELD curve bootstrapping must reject explicitly
    par_snap = build_market_snapshot(
        snapshot_id="PAR-SNAP",
        as_of=as_of,
        valuation_date=date(2026, 1, 1),
        currency="INR",
        quotes=[
            MarketQuote(
                instrument_id="PAR-2Y",
                instrument_type=InstrumentType.SWAP,
                currency="INR",
                observation_date=date(2026, 1, 1),
                observed_at=as_of,
                maturity_date=date(2028, 1, 1),
                quote_convention=QuoteConvention.PAR_YIELD,
                mid_rate=Decimal("0.07"),
                source="FBIL",
            )
        ],
    )
    with pytest.raises(ValidationError):
        build_curve_from_snapshot(par_snap, _cfg())
