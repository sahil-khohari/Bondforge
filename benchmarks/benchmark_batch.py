"""Reproducible batch pricing benchmarks comparing sequential vs bounded parallel execution."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from benchmarks._common import collect_environment_metadata, measure_latency_distribution
from bondforge.batch import BatchExecutionMode, BatchPriceItem, price_batch
from bondforge.models import BondTermSheet, CompoundingConvention, CouponFrequency, DayCountConvention
from bondforge.yield_curve import (
    CurveConstructionConfig,
    ExtrapolationPolicy,
    InterpolationMethod,
    build_curve_from_zero_rates,
)


def _synthetic_batch(size: int) -> list[BatchPriceItem]:
    val_date = date(2026, 1, 15)
    curve = build_curve_from_zero_rates(
        [
            (date(2027, 1, 15), Decimal("0.065")),
            (date(2029, 1, 15), Decimal("0.070")),
            (date(2031, 1, 15), Decimal("0.075")),
        ],
        CurveConstructionConfig(
            curve_id="SYNTH-BATCH-CURVE",
            currency="INR",
            valuation_date=val_date,
            day_count=DayCountConvention.ACT_365F,
            compounding=CompoundingConvention.CONTINUOUS,
            interpolation=InterpolationMethod.LOG_LINEAR_DF,
            extrapolation=ExtrapolationPolicy.FLAT_FORWARD,
        ),
    )

    items: list[BatchPriceItem] = []
    for i in range(size):
        mat_year = 2028 + (i % 8)
        ts = BondTermSheet(
            bond_id=f"SYNTH-BATCH-{i:04d}",
            issue_date=val_date,
            maturity_date=date(mat_year, 1, 15),
            coupon_rate=Decimal("0.07") + Decimal(i % 10) * Decimal("0.0025"),
            frequency=CouponFrequency.SEMI_ANNUAL,
            day_count=DayCountConvention.THIRTY_360_US,
        )
        if i % 2 == 0:
            items.append(
                BatchPriceItem(
                    term_sheet=ts,
                    settlement_date=date(2026, 4, 15),
                    pricing_method="YTM",
                    ytm=Decimal("0.075"),
                )
            )
        else:
            items.append(
                BatchPriceItem(
                    term_sheet=ts,
                    settlement_date=date(2026, 4, 15),
                    pricing_method="CURVE",
                    curve=curve,
                )
            )
    return items


def run_batch_benchmarks() -> dict[str, Any]:
    out: dict[str, Any] = {
        "methodology": "Mixed synthetic YTM + Curve batch pricing; measures whole-batch latency and per-bond effective throughput.",
        "environment": collect_environment_metadata(),
        "batches": {},
    }

    for label, size, iters in (("small_25", 25, 30), ("medium_100", 100, 15), ("large_500", 500, 8)):
        items = _synthetic_batch(size)
        seq = measure_latency_distribution(
            lambda b=items, n=size: price_batch(
                b, execution_mode=BatchExecutionMode.SEQUENTIAL, max_batch_size=max(1000, n)
            ),
            warmup=3,
            iterations=iters,
        )
        par4 = measure_latency_distribution(
            lambda b=items, n=size: price_batch(
                b, execution_mode=BatchExecutionMode.PARALLEL, max_workers=4, max_batch_size=max(1000, n)
            ),
            warmup=3,
            iterations=iters,
        )
        par8 = measure_latency_distribution(
            lambda b=items, n=size: price_batch(
                b, execution_mode=BatchExecutionMode.PARALLEL, max_workers=8, max_batch_size=max(1000, n)
            ),
            warmup=3,
            iterations=iters,
        )
        for stats in (seq, par4, par8):
            stats["effective_bonds_per_sec"] = stats["throughput_ops_per_sec"] * size
        out["batches"][label] = {
            "batch_size": size,
            "sequential": seq,
            "parallel_4_workers": par4,
            "parallel_8_workers": par8,
        }
    return out


if __name__ == "__main__":
    import json

    print(json.dumps(run_batch_benchmarks(), indent=2))
