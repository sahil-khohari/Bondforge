"""Concurrency tests across 1, 2, 4, 8, 16, and 32 workers for core engine and FastAPI."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from bondforge.api import create_app
from bondforge.batch import BatchExecutionMode, BatchPriceItem, price_batch
from bondforge.config import AppSettings
from bondforge.models import BondTermSheet, CouponFrequency, DayCountConvention
from bondforge.pricing import price_from_curve, price_from_yield
from bondforge.yield_curve import (
    CurveConstructionConfig,
    ExtrapolationPolicy,
    build_curve_from_zero_rates,
)


def _distinct_case(i: int) -> tuple[BondTermSheet, date, Decimal]:
    bond = BondTermSheet(
        bond_id=f"CONC-{i:03d}",
        face_value=Decimal("100") + Decimal(i % 5) * Decimal("100"),
        issue_date=date(2026, 1, 15),
        maturity_date=date(2028 + (i % 6), 1, 15),
        coupon_rate=Decimal("0.06") + Decimal(i % 7) * Decimal("0.005"),
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.THIRTY_360_US,
    )
    settle = date(2026, 4, 15)
    ytm = Decimal("0.055") + Decimal(i % 9) * Decimal("0.004")
    return bond, settle, ytm


@pytest.mark.parametrize("workers", [1, 2, 4, 8, 16, 32])
def test_core_concurrent_pricing_across_worker_counts(workers: int) -> None:
    cases = [_distinct_case(i) for i in range(64)]
    sequential_ref = [price_from_yield(b, s, y) for b, s, y in cases]

    curve = build_curve_from_zero_rates(
        [(date(2027, 1, 15), Decimal("0.065")), (date(2034, 1, 15), Decimal("0.075"))],
        CurveConstructionConfig(
            curve_id="CONC-C",
            currency="INR",
            valuation_date=date(2026, 1, 15),
            extrapolation=ExtrapolationPolicy.FLAT_FORWARD,
        ),
    )
    curve_ref = [price_from_curve(b, s, curve) for b, s, _ in cases]

    with ThreadPoolExecutor(max_workers=workers) as pool:
        ytm_out = list(pool.map(lambda c: price_from_yield(c[0], c[1], c[2]), cases))
        curve_out = list(pool.map(lambda c: price_from_curve(c[0], c[1], curve), cases))

    assert ytm_out == sequential_ref
    assert curve_out == curve_ref


def test_concurrent_batch_and_fastapi_audit_integrity() -> None:
    app = create_app(AppSettings.from_env())
    client = TestClient(app)

    cases = [_distinct_case(i) for i in range(40)]
    expected = {b.bond_id: str(price_from_yield(b, s, y).dirty_price) for b, s, y in cases}

    def post_one(case: tuple[BondTermSheet, date, Decimal]) -> tuple[str, str, int]:
        b, s, y = case
        res = client.post(
            "/api/v1/bonds/price",
            json={
                "term_sheet": b.model_dump(mode="json"),
                "settlement_date": s.isoformat(),
                "pricing_method": "YTM",
                "ytm": str(y),
            },
        )
        body = res.json()
        return body["bond_id"], body["dirty_price"], res.status_code

    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(post_one, cases))

    for bid, dirty, status in results:
        assert status == 200
        assert Decimal(dirty) == Decimal(expected[bid])

    audit = client.get("/api/v1/audit/summary").json()
    assert audit["total_calculations"] == 40

    # Parallel batch preserves exact items without duplicates or drops
    batch_items = [
        BatchPriceItem(term_sheet=b, settlement_date=s, pricing_method="YTM", ytm=y)
        for b, s, y in cases
    ]
    batch_res = price_batch(
        batch_items, execution_mode=BatchExecutionMode.PARALLEL, max_workers=16
    )
    assert batch_res.succeeded == 40
    assert [it.bond_id for it in batch_res.items] == [b.bond_id for b, _, _ in cases]
