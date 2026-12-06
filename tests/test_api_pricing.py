"""Integration tests verifying exact parity between FastAPI pricing/schedule endpoints and core engine."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient

from bondforge.api import create_app
from bondforge.config import AppSettings
from bondforge.models import BondTermSheet, CompoundingConvention, CouponFrequency, DayCountConvention
from bondforge.pricing import price_from_curve, price_from_yield
from bondforge.schedules import generate_schedule
from bondforge.yield_curve import (
    CurveConstructionConfig,
    ExtrapolationPolicy,
    InterpolationMethod,
    build_curve_from_zero_rates,
)


def _client() -> TestClient:
    return TestClient(create_app(AppSettings.from_env()))


def _term_sheet_dict() -> dict:
    return {
        "bond_id": "API-PARITY-5Y",
        "face_value": "100",
        "currency": "INR",
        "issue_date": "2026-01-15",
        "maturity_date": "2031-01-15",
        "coupon_type": "FIXED",
        "coupon_rate": "0.08",
        "frequency": 2,
        "day_count": "30/360_US",
    }


def test_api_ytm_pricing_matches_direct_engine_exactly() -> None:
    client = _client()
    ts_dict = _term_sheet_dict()
    settle = date(2026, 4, 15)
    ytm = Decimal("0.075")

    api_res = client.post(
        "/api/v1/bonds/price",
        json={
            "term_sheet": ts_dict,
            "settlement_date": settle.isoformat(),
            "pricing_method": "YTM",
            "ytm": str(ytm),
            "compounding": "PERIODIC",
        },
    )
    assert api_res.status_code == 200
    body = api_res.json()

    direct = price_from_yield(BondTermSheet.model_validate(ts_dict), settle, ytm)
    assert Decimal(body["dirty_price"]) == direct.dirty_price
    assert Decimal(body["clean_price"]) == direct.clean_price
    assert Decimal(body["accrued_interest"]) == direct.accrued_interest
    assert Decimal(body["ytm"]) == direct.ytm
    assert body["audit_record"]["instrument_id"] == "API-PARITY-5Y"

    # Audit summary increments
    audit = client.get("/api/v1/audit/summary").json()
    assert audit["total_calculations"] == 1


def test_api_curve_pricing_matches_direct_engine_exactly() -> None:
    client = _client()
    ts_dict = _term_sheet_dict()
    settle = date(2026, 4, 15)
    nodes = [("2027-01-15", "0.065"), ("2031-01-15", "0.075")]

    curve_payload = {
        "config": {
            "curve_id": "PARITY-CURVE",
            "currency": "INR",
            "valuation_date": "2026-01-15",
            "day_count": "ACT/365F",
            "compounding": "CONTINUOUS",
            "interpolation": "LOG_LINEAR_DF",
            "extrapolation": "FLAT_FORWARD",
        },
        "zero_nodes": [{"maturity_date": d, "value": v} for d, v in nodes],
    }

    res1 = client.post(
        "/api/v1/bonds/price",
        json={
            "term_sheet": ts_dict,
            "settlement_date": settle.isoformat(),
            "pricing_method": "CURVE",
            "curve": curve_payload,
            "credit_spread": "0.005",
        },
    )
    res2 = client.post(
        "/api/v1/curves/price",
        json={
            "term_sheet": ts_dict,
            "settlement_date": settle.isoformat(),
            "curve": curve_payload,
            "credit_spread": "0.005",
        },
    )
    assert res1.status_code == 200
    assert res2.status_code == 200

    direct_curve = build_curve_from_zero_rates(
        [(date.fromisoformat(d), Decimal(v)) for d, v in nodes],
        CurveConstructionConfig(
            curve_id="PARITY-CURVE",
            currency="INR",
            valuation_date=date(2026, 1, 15),
            day_count=DayCountConvention.ACT_365F,
            compounding=CompoundingConvention.CONTINUOUS,
            interpolation=InterpolationMethod.LOG_LINEAR_DF,
            extrapolation=ExtrapolationPolicy.FLAT_FORWARD,
        ),
    )
    direct = price_from_curve(
        BondTermSheet.model_validate(ts_dict),
        settle,
        direct_curve,
        credit_spread=Decimal("0.005"),
    )

    for b in (res1.json(), res2.json()):
        assert Decimal(b["dirty_price"]) == direct.dirty_price
        assert Decimal(b["clean_price"]) == direct.clean_price
        assert Decimal(b["accrued_interest"]) == direct.accrued_interest
        assert b["ytm"] is None


def test_api_cashflows_and_invalid_pricing_requests() -> None:
    client = _client()
    ts_dict = _term_sheet_dict()

    cf_res = client.post("/api/v1/bonds/cashflows", json={"term_sheet": ts_dict})
    assert cf_res.status_code == 200
    direct_sched = generate_schedule(BondTermSheet.model_validate(ts_dict))
    assert len(cf_res.json()["schedule"]["cashflows"]) == len(direct_sched.cashflows)
    assert Decimal(cf_res.json()["total_principal"]) == Decimal("100")

    # Missing ytm in YTM mode -> 422
    bad_ytm = client.post(
        "/api/v1/bonds/price",
        json={
            "term_sheet": ts_dict,
            "settlement_date": "2026-04-15",
            "pricing_method": "YTM",
        },
    )
    assert bad_ytm.status_code == 422

    # Invalid maturity <= issue -> 422
    bad_ts = dict(ts_dict)
    bad_ts["maturity_date"] = "2025-01-15"
    bad_dates = client.post(
        "/api/v1/bonds/price",
        json={
            "term_sheet": bad_ts,
            "settlement_date": "2026-04-15",
            "pricing_method": "YTM",
            "ytm": "0.08",
        },
    )
    assert bad_dates.status_code == 422
