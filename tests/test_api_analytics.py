"""Integration tests verifying FastAPI yield, risk, and demand elasticity endpoints against core engine."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
import json
from pathlib import Path

from fastapi.testclient import TestClient

from bondforge.analytics import analyze_yields, compute_convexity, compute_duration, compute_dv01_pv01
from bondforge.api import create_app
from bondforge.config import AppSettings
from bondforge.demand import DemandDataset, estimate_log_log_elasticity
from bondforge.models import BondTermSheet, OptionEvent, PriceQuoteType


def _client() -> TestClient:
    return TestClient(create_app(AppSettings.from_env()))


def _callable_bond_dict() -> dict:
    return {
        "bond_id": "API-CALL-4Y",
        "face_value": "100",
        "currency": "INR",
        "issue_date": "2026-01-15",
        "maturity_date": "2030-01-15",
        "coupon_type": "FIXED",
        "coupon_rate": "0.08",
        "frequency": 2,
        "day_count": "30/360_US",
        "call_put_schedule": [
            {"exercise_date": "2028-01-15", "exercise_price": "101.5", "option_type": "CALL"}
        ],
    }


def test_api_yield_analytics_matches_direct_engine() -> None:
    client = _client()
    ts_dict = _callable_bond_dict()
    settle = date(2026, 4, 15)
    target = Decimal("104.25")

    res = client.post(
        "/api/v1/bonds/yield",
        json={
            "term_sheet": ts_dict,
            "settlement_date": settle.isoformat(),
            "target_price": str(target),
            "quote_type": "CLEAN",
            "compounding": "PERIODIC",
        },
    )
    assert res.status_code == 200
    body = res.json()["result"]

    direct = analyze_yields(
        BondTermSheet.model_validate(ts_dict),
        settle,
        target,
        quote_type=PriceQuoteType.CLEAN,
    )
    assert Decimal(body["ytm"]) == direct.ytm
    assert Decimal(body["ytc"]) == direct.ytc
    assert Decimal(body["ytw"]) == direct.ytw
    assert body["worst_event_type"] == direct.worst_event_type


def test_api_risk_analytics_ytm_and_curve_modes() -> None:
    client = _client()
    ts_dict = _callable_bond_dict()
    ts_dict["call_put_schedule"] = []
    settle = date(2026, 4, 15)
    ytm = Decimal("0.075")

    ytm_res = client.post(
        "/api/v1/bonds/analytics",
        json={
            "term_sheet": ts_dict,
            "settlement_date": settle.isoformat(),
            "pricing_method": "YTM",
            "ytm": str(ytm),
        },
    )
    assert ytm_res.status_code == 200
    body = ytm_res.json()

    ts_obj = BondTermSheet.model_validate(ts_dict)
    assert Decimal(body["duration"]["macaulay_duration"]) == compute_duration(ts_obj, settle, ytm).macaulay_duration
    assert Decimal(body["duration"]["modified_duration"]) == compute_duration(ts_obj, settle, ytm).modified_duration
    assert Decimal(body["convexity"]["convexity"]) == compute_convexity(ts_obj, settle, ytm).convexity
    assert Decimal(body["risk_measures"]["dv01_analytic"]) == compute_dv01_pv01(ts_obj, settle, ytm).dv01_analytic
    assert len(body["sensitivity"]["scenarios"]) == 7

    # Curve mode effective risk
    curve_res = client.post(
        "/api/v1/bonds/analytics",
        json={
            "term_sheet": ts_dict,
            "settlement_date": settle.isoformat(),
            "pricing_method": "CURVE",
            "curve": {
                "config": {
                    "curve_id": "RISK-C",
                    "currency": "INR",
                    "valuation_date": "2026-01-15",
                    "day_count": "ACT/365F",
                    "compounding": "CONTINUOUS",
                    "interpolation": "LOG_LINEAR_DF",
                    "extrapolation": "FLAT_FORWARD",
                },
                "zero_nodes": [
                    {"maturity_date": "2027-01-15", "value": "0.065"},
                    {"maturity_date": "2030-01-15", "value": "0.075"},
                ],
            },
        },
    )
    assert curve_res.status_code == 200
    c_body = curve_res.json()
    assert Decimal(c_body["curve_effective_risk"]["effective_duration"]) > Decimal("0")
    assert Decimal(c_body["curve_effective_risk"]["effective_convexity"]) > Decimal("0")


def test_api_demand_elasticity_available_unavailable_and_validation() -> None:
    client = _client()

    # 1. Missing dataset reports explicit unavailable status (never inferred from duration)
    unavail_res = client.post(
        "/api/v1/demand/elasticity",
        json={
            "bond_id": "YUBI-CORP-2031-8PCT",
            "dataset": None,
        },
    )
    assert unavail_res.status_code == 200
    assert unavail_res.json()["availability"]["elasticity_available"] is False
    assert unavail_res.json()["log_log_result"] is None

    # 2. Labelled synthetic dataset + arc pair matches direct demand module exactly
    synth_path = Path(__file__).resolve().parents[1] / "data" / "sample_demand_synthetic.json"
    synth_json = json.loads(synth_path.read_text(encoding="utf-8"))
    ok_res = client.post(
        "/api/v1/demand/elasticity",
        json={
            "bond_id": "YUBI-CORP-2031-8PCT",
            "arc_pair": [
                {
                    "price": "100.00",
                    "quantity": "998.0",
                    "unit_price": "per_100_face_value",
                    "unit_quantity": "crore_inr_notional",
                },
                {
                    "price": "105.00",
                    "quantity": "872.0",
                    "unit_price": "per_100_face_value",
                    "unit_quantity": "crore_inr_notional",
                },
            ],
            "dataset": synth_json,
            "run_holdout_validation": True,
        },
    )
    assert ok_res.status_code == 200
    ok_body = ok_res.json()
    assert ok_body["availability"]["elasticity_available"] is True
    assert Decimal(ok_body["arc_result"]["arc_elasticity"]) < Decimal("0")

    direct_fit = estimate_log_log_elasticity(DemandDataset.model_validate(synth_json))
    assert abs(ok_body["log_log_result"]["elasticity_beta"] - direct_fit.elasticity_beta) < 1e-12
    assert ok_body["validation_result"]["test_size"] >= 2

    # 3. Degenerate identical prices -> 422 VALIDATION_ERROR
    bad_ds = dict(synth_json)
    bad_ds["observations"] = [
        {"price": "100", "quantity": str(100 + i), "unit_price": "p", "unit_quantity": "q"}
        for i in range(6)
    ]
    bad_res = client.post(
        "/api/v1/demand/elasticity",
        json={"bond_id": "BAD", "dataset": bad_ds},
    )
    assert bad_res.status_code == 422
    assert bad_res.json()["error_code"] == "VALIDATION_ERROR"
