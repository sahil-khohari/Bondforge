"""FastAPI health, audit trail, market snapshot, curve validation, and error-handling tests."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

from fastapi.testclient import TestClient

from bondforge.api import create_app
from bondforge.config import AppSettings


def _client() -> TestClient:
    return TestClient(create_app(AppSettings.from_env()))


def test_health_audit_and_demo_datasets_endpoints() -> None:
    client = _client()
    res = client.get("/api/v1/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["engine_available"] is True
    assert "pricing" in body["modules"]
    assert "demand" in body["modules"]

    audit_res = client.get("/api/v1/audit/summary")
    assert audit_res.status_code == 200
    assert audit_res.json()["total_calculations"] == 0

    demo_res = client.get("/api/v1/demo-datasets")
    assert demo_res.status_code == 200
    demo = demo_res.json()
    assert len(demo["bonds"]) >= 1
    assert demo["synthetic_demand"]["is_synthetic"] is True


def test_market_snapshot_validation_and_staleness_error_handling() -> None:
    client = _client()
    payload = {
        "snapshot": {
            "snapshot_id": "API-SNAP-1",
            "as_of": "2026-01-15T10:00:00Z",
            "valuation_date": "2026-01-15",
            "currency": "INR",
            "quotes": [
                {
                    "instrument_id": "INR-1Y",
                    "instrument_type": "ZERO_BOND",
                    "currency": "INR",
                    "observation_date": "2026-01-15",
                    "observed_at": "2026-01-15T09:50:00Z",
                    "maturity_date": "2027-01-15",
                    "quote_convention": "ZERO_RATE",
                    "bid_rate": "0.065",
                    "mid_rate": "0.066",
                    "ask_rate": "0.067",
                    "source": "TEST",
                }
            ],
        },
        "max_staleness_seconds": 1800,
    }
    ok_res = client.post("/api/v1/market-data/snapshots", json=payload)
    assert ok_res.status_code == 200
    assert ok_res.json()["quote_count"] == 1
    assert len(ok_res.json()["content_hash"]) == 64

    # Tighten staleness to 60s -> 10-minute old quote fails cleanly with 422
    payload["max_staleness_seconds"] = 60
    stale_res = client.post("/api/v1/market-data/snapshots", json=payload)
    assert stale_res.status_code == 422
    assert stale_res.json()["error_code"] == "VALIDATION_ERROR"


def test_curve_validate_and_arbitrage_rejection() -> None:
    client = _client()
    req = {
        "curve": {
            "config": {
                "curve_id": "INR-API-CURVE",
                "currency": "INR",
                "valuation_date": "2026-01-15",
                "day_count": "ACT/365F",
                "compounding": "CONTINUOUS",
                "interpolation": "LOG_LINEAR_DF",
                "extrapolation": "FLAT_FORWARD",
                "allow_negative_rates": False,
                "enforce_monotone_discount": True,
            },
            "zero_nodes": [
                {"maturity_date": "2027-01-15", "value": "0.065"},
                {"maturity_date": "2029-01-15", "value": "0.072"},
            ],
        }
    }
    res = client.post("/api/v1/curves/validate", json=req)
    assert res.status_code == 200
    data = res.json()
    assert len(data["nodes"]) == 2
    assert len(data["forward_segments"]) == 1
    assert Decimal(data["forward_segments"][0]["continuous_forward"]) > Decimal("0.072")

    # Negative rate when allow_negative_rates=False triggers 422 CURVE_ARBITRAGE_ERROR
    req["curve"]["zero_nodes"][0]["value"] = "-0.005"
    err_res = client.post("/api/v1/curves/validate", json=req)
    assert err_res.status_code == 422
    assert err_res.json()["error_code"] == "CURVE_ARBITRAGE_ERROR"


def test_unhandled_schema_errors_do_not_leak_stack_traces() -> None:
    client = _client()
    bad = client.post("/api/v1/bonds/price", json={"unexpected": "payload"})
    assert bad.status_code == 422
    body = bad.json()
    assert body["error_code"] == "REQUEST_VALIDATION_ERROR"
    assert "Traceback" not in str(body)


def test_static_frontend_serving_spa_fallback_and_api_404_isolation() -> None:
    client = _client()

    # Root serves built React index.html
    root_res = client.get("/")
    assert root_res.status_code == 200
    assert "BONDForge" in root_res.text

    # Client-side route falls back cleanly to index.html
    spa_res = client.get("/dashboard/risk")
    assert spa_res.status_code == 200
    assert "BONDForge" in spa_res.text

    # Unknown API route returns clean JSON 404 rather than HTML index.html
    api_404 = client.get("/api/v1/does-not-exist")
    assert api_404.status_code == 404
    assert api_404.json()["error_code"] == "NOT_FOUND"

    # OpenAPI docs remain preserved
    assert client.get("/openapi.json").status_code == 200
    assert client.get("/docs").status_code == 200


def test_smoke_evaluation_cli_executes_cleanly() -> None:
    from bondforge.cli import run_smoke_evaluation

    report = run_smoke_evaluation()
    assert report["market_snapshot"]["quote_count"] == 6
    assert len(report["bonds"]) == 3
    assert report["batch_summary"]["succeeded"] == 6
    assert report["batch_summary"]["failed"] == 0
    assert report["synthetic_demand_demo"]["is_synthetic_demo_only"] is True
