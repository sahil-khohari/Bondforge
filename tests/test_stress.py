"""Stress workloads (100, 500, 1000 requests) and adversarial input resilience tests."""

from __future__ import annotations

import tracemalloc
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from bondforge.api import create_app
from bondforge.batch import BatchExecutionMode, BatchFailurePolicy, BatchPriceItem, price_batch
from bondforge.config import AppSettings
from bondforge.exceptions import ValidationError
from bondforge.market_data import InstrumentType, MarketQuote, QuoteConvention, build_market_snapshot
from bondforge.models import BondTermSheet, CouponFrequency, DayCountConvention
from bondforge.pricing import price_from_yield


@pytest.mark.parametrize("workload_size", [100, 500, 1000])
def test_stress_workloads_and_memory_stability(workload_size: int) -> None:
    items = [
        BatchPriceItem(
            term_sheet=BondTermSheet(
                bond_id=f"STRESS-{i:04d}",
                face_value=Decimal("100"),
                issue_date=date(2026, 1, 15),
                maturity_date=date(2028 + (i % 15), 1, 15),
                coupon_rate=Decimal("0.06") + Decimal(i % 8) * Decimal("0.005"),
                frequency=CouponFrequency.SEMI_ANNUAL,
                day_count=DayCountConvention.THIRTY_360_US,
            ),
            settlement_date=date(2026, 4, 15),
            pricing_method="YTM",
            ytm=Decimal("0.075"),
        )
        for i in range(workload_size)
    ]

    tracemalloc.start()
    summary = price_batch(
        items,
        execution_mode=BatchExecutionMode.PARALLEL,
        max_workers=4,
        max_batch_size=1000,
    )
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    assert summary.total_items == workload_size
    assert summary.succeeded == workload_size
    assert summary.failed == 0
    assert summary.throughput_per_sec > 0.0
    # Ensure peak traced Python memory stays well bounded (< 50 MB for 1000 items)
    assert peak_bytes < 50 * 1024 * 1024


def test_adversarial_extreme_valid_and_invalid_inputs() -> None:
    # 1. Valid extremes: 100-year maturity, negative yield, very high yield, large notional
    century = BondTermSheet(
        bond_id="CENTURY-100Y",
        face_value=Decimal("1000000000000"),
        issue_date=date(2026, 1, 15),
        maturity_date=date(2126, 1, 15),
        coupon_rate=Decimal("0.05"),
        frequency=CouponFrequency.ANNUAL,
        day_count=DayCountConvention.ACT_365F,
    )
    neg_y = price_from_yield(century, date(2026, 4, 15), Decimal("-0.015"))
    high_y = price_from_yield(century, date(2026, 4, 15), Decimal("0.95"))
    assert neg_y.dirty_price > century.face_value
    assert Decimal("0") < high_y.dirty_price < century.face_value

    # 2. Adversarial invalid inputs via API: oversized batch, duplicate instruments, bad day count, invalid dates
    app = create_app(AppSettings.from_env().model_copy(update={"max_batch_size": 10}))
    client = TestClient(app)

    # Oversized batch rejected
    valid_item = {
        "term_sheet": {
            "bond_id": "ADV-1",
            "face_value": "100",
            "currency": "INR",
            "issue_date": "2026-01-15",
            "maturity_date": "2030-01-15",
            "coupon_type": "FIXED",
            "coupon_rate": "0.08",
            "frequency": 2,
            "day_count": "30/360_US",
        },
        "settlement_date": "2026-04-15",
        "pricing_method": "YTM",
        "ytm": "0.08",
    }
    over_res = client.post("/api/v1/bonds/price/batch", json={"items": [valid_item] * 11})
    assert over_res.status_code == 422

    # Invalid day-count rejected cleanly
    bad_dcc = dict(valid_item)
    bad_dcc["term_sheet"] = {**valid_item["term_sheet"], "day_count": "BUS/252"}
    assert client.post("/api/v1/bonds/price", json=bad_dcc).status_code == 422

    # Duplicate market instruments rejected
    from datetime import datetime, timezone

    ts_utc = datetime(2026, 1, 15, 10, 0, tzinfo=timezone.utc)
    q = MarketQuote(
        instrument_id="DUP-1",
        instrument_type=InstrumentType.ZERO_BOND,
        currency="INR",
        observation_date=date(2026, 1, 15),
        observed_at=ts_utc,
        maturity_date=date(2027, 1, 15),
        quote_convention=QuoteConvention.ZERO_RATE,
        mid_rate=Decimal("0.06"),
        source="ADV",
    )
    with pytest.raises(ValidationError):
        build_market_snapshot(
            snapshot_id="ADV-DUP",
            as_of=ts_utc,
            valuation_date=date(2026, 1, 15),
            currency="INR",
            quotes=[q, q],
        )

    # Recovery after stress/error bursts: valid pricing still returns exact 200
    rec_res = client.post("/api/v1/bonds/price", json=valid_item)
    assert rec_res.status_code == 200
