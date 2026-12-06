"""Tests for batch pricing engine and POST /api/v1/bonds/price/batch endpoint."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from bondforge.api import create_app
from bondforge.batch import (
    BatchExecutionMode,
    BatchFailurePolicy,
    BatchPriceItem,
    price_batch,
)
from bondforge.config import AppSettings
from bondforge.exceptions import ValidationError
from bondforge.models import BondTermSheet, CompoundingConvention, CouponFrequency, DayCountConvention
from bondforge.pricing import price_from_curve, price_from_yield
from bondforge.yield_curve import (
    CurveConstructionConfig,
    ExtrapolationPolicy,
    build_curve_from_zero_rates,
)


def _bond(bid: str, coupon: str = "0.08") -> BondTermSheet:
    return BondTermSheet(
        bond_id=bid,
        issue_date=date(2026, 1, 15),
        maturity_date=date(2031, 1, 15),
        coupon_rate=Decimal(coupon),
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.THIRTY_360_US,
    )


def _curve():
    return build_curve_from_zero_rates(
        [(date(2027, 1, 15), Decimal("0.065")), (date(2031, 1, 15), Decimal("0.075"))],
        CurveConstructionConfig(
            curve_id="BATCH-C1",
            currency="INR",
            valuation_date=date(2026, 1, 15),
            extrapolation=ExtrapolationPolicy.FLAT_FORWARD,
        ),
    )


def test_batch_sequential_and_parallel_preserve_order_and_parity() -> None:
    curve = _curve()
    settle = date(2026, 4, 15)
    items = [
        BatchPriceItem(term_sheet=_bond("B-0", "0.07"), settlement_date=settle, pricing_method="YTM", ytm=Decimal("0.075")),
        BatchPriceItem(term_sheet=_bond("B-1", "0.08"), settlement_date=settle, pricing_method="CURVE", curve=curve),
        BatchPriceItem(term_sheet=_bond("B-2", "0.09"), settlement_date=settle, pricing_method="YTM", ytm=Decimal("0.082")),
    ]

    seq = price_batch(items, execution_mode=BatchExecutionMode.SEQUENTIAL)
    par = price_batch(items, execution_mode=BatchExecutionMode.PARALLEL, max_workers=4)

    assert seq.succeeded == 3 and seq.failed == 0
    assert par.succeeded == 3 and par.failed == 0
    assert [o.bond_id for o in seq.items] == ["B-0", "B-1", "B-2"]
    assert [o.index for o in par.items] == [0, 1, 2]

    # Exact parity against direct scalar calls and between sequential & parallel
    assert seq.items[0].result.dirty_price == price_from_yield(_bond("B-0", "0.07"), settle, Decimal("0.075")).dirty_price
    assert seq.items[1].result.dirty_price == price_from_curve(_bond("B-1", "0.08"), settle, curve).dirty_price
    for s_item, p_item in zip(seq.items, par.items):
        assert s_item.result == p_item.result


def test_batch_partial_vs_all_or_nothing_failure_policies() -> None:
    settle = date(2026, 4, 15)
    items = [
        BatchPriceItem(term_sheet=_bond("OK-1"), settlement_date=settle, pricing_method="YTM", ytm=Decimal("0.08")),
        BatchPriceItem(term_sheet=_bond("BAD-MISSING-YTM"), settlement_date=settle, pricing_method="YTM", ytm=None),
        BatchPriceItem(term_sheet=_bond("BAD-MATURED"), settlement_date=date(2031, 1, 15), pricing_method="YTM", ytm=Decimal("0.08")),
    ]

    partial = price_batch(items, failure_policy=BatchFailurePolicy.PARTIAL)
    assert partial.total_items == 3
    assert partial.succeeded == 1
    assert partial.failed == 2
    assert partial.items[0].status == "SUCCESS"
    assert partial.items[1].status == "FAILED" and partial.items[1].error_code == "VALIDATION_ERROR"
    assert partial.items[2].status == "FAILED" and partial.items[2].error_code == "VALIDATION_ERROR"

    with pytest.raises(ValidationError):
        price_batch(items, failure_policy=BatchFailurePolicy.ALL_OR_NOTHING)

    with pytest.raises(ValidationError):
        price_batch(items, max_batch_size=2)


def test_api_batch_endpoint_partial_order_and_size_limit() -> None:
    app = create_app(AppSettings.from_env().model_copy(update={"max_batch_size": 5}))
    client = TestClient(app)

    ts = {
        "bond_id": "BATCH-API-1",
        "face_value": "100",
        "currency": "INR",
        "issue_date": "2026-01-15",
        "maturity_date": "2031-01-15",
        "coupon_type": "FIXED",
        "coupon_rate": "0.08",
        "frequency": 2,
        "day_count": "30/360_US",
    }
    res = client.post(
        "/api/v1/bonds/price/batch",
        json={
            "items": [
                {"term_sheet": ts, "settlement_date": "2026-04-15", "pricing_method": "YTM", "ytm": "0.075"},
                {"term_sheet": {**ts, "bond_id": "BATCH-API-BAD"}, "settlement_date": "2026-04-15", "pricing_method": "YTM"},
                {"term_sheet": {**ts, "bond_id": "BATCH-API-2"}, "settlement_date": "2026-04-15", "pricing_method": "YTM", "ytm": "0.085"},
            ],
            "failure_policy": "PARTIAL",
            "execution_mode": "PARALLEL",
            "max_workers": 2,
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["total_items"] == 3
    assert body["succeeded"] == 2
    assert body["failed"] == 1
    assert [it["index"] for it in body["items"]] == [0, 1, 2]
    assert body["items"][1]["status"] == "FAILED"

    # Exceeding max_batch_size=5 triggers structured 422 error
    oversized = client.post(
        "/api/v1/bonds/price/batch",
        json={
            "items": [
                {"term_sheet": ts, "settlement_date": "2026-04-15", "pricing_method": "YTM", "ytm": "0.075"}
                for _ in range(6)
            ]
        },
    )
    assert oversized.status_code == 422
    assert oversized.json()["error_code"] == "VALIDATION_ERROR"
