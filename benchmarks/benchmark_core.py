"""Reproducible core pricing, curve pricing, and analytics benchmarks (synthetic workloads)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from benchmarks._common import collect_environment_metadata, measure_latency_distribution
from bondforge.analytics import (
    analyze_yield_sensitivity,
    compute_convexity,
    compute_curve_effective_risk,
    compute_duration,
    compute_dv01_pv01,
)
from bondforge.models import BondTermSheet, CompoundingConvention, CouponFrequency, DayCountConvention
from bondforge.pricing import price_from_curve, price_from_yield
from bondforge.yield_curve import (
    CurveConstructionConfig,
    ExtrapolationPolicy,
    InterpolationMethod,
    build_curve_from_zero_rates,
)


def _make_curve(num_nodes: int, interp: InterpolationMethod):
    val = date(2026, 1, 15)
    nodes = [
        (
            val + timedelta(days=int(round((i + 1) * (365.0 * 30.0 / num_nodes)))),
            Decimal("0.060") + Decimal(i) * Decimal("0.0005"),
        )
        for i in range(num_nodes)
    ]
    return build_curve_from_zero_rates(
        nodes,
        CurveConstructionConfig(
            curve_id=f"SYNTH-CURVE-{num_nodes}",
            currency="INR",
            valuation_date=val,
            day_count=DayCountConvention.ACT_365F,
            compounding=CompoundingConvention.CONTINUOUS,
            interpolation=interp,
            extrapolation=ExtrapolationPolicy.FLAT_FORWARD,
        ),
    )


def run_core_benchmarks() -> dict[str, Any]:
    val_date = date(2026, 1, 15)
    settle = date(2026, 4, 15)

    bond_5y_sa = BondTermSheet(
        bond_id="SYNTH-5Y-SA",
        issue_date=val_date,
        maturity_date=date(2031, 1, 15),
        coupon_rate=Decimal("0.08"),
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.THIRTY_360_US,
    )
    bond_30y_sa = BondTermSheet(
        bond_id="SYNTH-30Y-SA",
        issue_date=val_date,
        maturity_date=date(2056, 1, 15),
        coupon_rate=Decimal("0.075"),
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.ACT_ACT_ICMA,
    )
    bond_5y_mo = BondTermSheet(
        bond_id="SYNTH-5Y-MO",
        issue_date=val_date,
        maturity_date=date(2031, 1, 15),
        coupon_rate=Decimal("0.08"),
        frequency=CouponFrequency.MONTHLY,
        day_count=DayCountConvention.ACT_365F,
    )

    curve_small = _make_curve(5, InterpolationMethod.LOG_LINEAR_DF)
    curve_med = _make_curve(25, InterpolationMethod.LOG_LINEAR_DF)
    curve_large = _make_curve(100, InterpolationMethod.LOG_LINEAR_DF)
    curve_lin_zero = _make_curve(25, InterpolationMethod.LINEAR_ZERO)

    results: dict[str, Any] = {
        "methodology": "In-process Python perf_counter_ns after warm-up; synthetic term sheets and curves.",
        "environment": collect_environment_metadata(),
        "core_pricing": {
            "ytm_5y_semiannual_30_360": measure_latency_distribution(
                lambda: price_from_yield(bond_5y_sa, settle, Decimal("0.0785")),
                warmup=30,
                iterations=500,
            ),
            "ytm_5y_monthly_act365": measure_latency_distribution(
                lambda: price_from_yield(bond_5y_mo, settle, Decimal("0.0785")),
                warmup=20,
                iterations=300,
            ),
            "ytm_30y_semiannual_icma": measure_latency_distribution(
                lambda: price_from_yield(bond_30y_sa, settle, Decimal("0.0760")),
                warmup=20,
                iterations=250,
            ),
        },
        "curve_pricing": {
            "small_5_nodes_log_linear": measure_latency_distribution(
                lambda: price_from_curve(bond_5y_sa, settle, curve_small),
                warmup=30,
                iterations=500,
            ),
            "medium_25_nodes_log_linear": measure_latency_distribution(
                lambda: price_from_curve(bond_5y_sa, settle, curve_med),
                warmup=30,
                iterations=500,
            ),
            "large_100_nodes_log_linear": measure_latency_distribution(
                lambda: price_from_curve(bond_5y_sa, settle, curve_large),
                warmup=20,
                iterations=300,
            ),
            "medium_25_nodes_linear_zero": measure_latency_distribution(
                lambda: price_from_curve(bond_5y_sa, settle, curve_lin_zero),
                warmup=20,
                iterations=300,
            ),
        },
        "analytics": {
            "duration_5y": measure_latency_distribution(
                lambda: compute_duration(bond_5y_sa, settle, Decimal("0.0785")),
                warmup=20,
                iterations=300,
            ),
            "convexity_5y": measure_latency_distribution(
                lambda: compute_convexity(bond_5y_sa, settle, Decimal("0.0785")),
                warmup=20,
                iterations=300,
            ),
            "dv01_5y": measure_latency_distribution(
                lambda: compute_dv01_pv01(bond_5y_sa, settle, Decimal("0.0785")),
                warmup=20,
                iterations=200,
            ),
            "sensitivity_7_shocks_5y": measure_latency_distribution(
                lambda: analyze_yield_sensitivity(bond_5y_sa, settle, Decimal("0.0785")),
                warmup=10,
                iterations=100,
            ),
            "curve_effective_risk_5y": measure_latency_distribution(
                lambda: compute_curve_effective_risk(bond_5y_sa, settle, curve_small),
                warmup=10,
                iterations=100,
            ),
        },
    }
    return results


if __name__ == "__main__":
    import json

    print(json.dumps(run_core_benchmarks(), indent=2))
