"""API latency benchmarks clearly distinguishing in-process ASGI TestClient vs live loopback HTTP."""

from __future__ import annotations

import socket
import threading
import time
from typing import Any

import httpx
import uvicorn
from fastapi.testclient import TestClient

from benchmarks._common import collect_environment_metadata, measure_latency_distribution
from bondforge.api import create_app
from bondforge.config import AppSettings


def _sample_price_payload() -> dict[str, Any]:
    return {
        "term_sheet": {
            "bond_id": "SYNTH-API-5Y",
            "face_value": "100",
            "currency": "INR",
            "issue_date": "2026-01-15",
            "maturity_date": "2031-01-15",
            "coupon_type": "FIXED",
            "coupon_rate": "0.08",
            "frequency": 2,
            "day_count": "30/360_US",
        },
        "settlement_date": "2026-04-15",
        "pricing_method": "YTM",
        "ytm": "0.0785",
        "compounding": "PERIODIC",
    }


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def run_api_benchmarks() -> dict[str, Any]:
    app = create_app(AppSettings.from_env())
    payload = _sample_price_payload()
    batch_payload = {
        "items": [payload for _ in range(50)],
        "failure_policy": "PARTIAL",
        "execution_mode": "SEQUENTIAL",
    }

    # 1. In-process ASGI TestClient (excludes TCP/socket stack; explicitly labelled)
    client = TestClient(app)
    in_process_single = measure_latency_distribution(
        lambda: client.post("/api/v1/bonds/price", json=payload).raise_for_status(),
        warmup=15,
        iterations=150,
    )
    in_process_batch_50 = measure_latency_distribution(
        lambda: client.post("/api/v1/bonds/price/batch", json=batch_payload).raise_for_status(),
        warmup=5,
        iterations=25,
    )

    # 2. Real local TCP loopback HTTP via Uvicorn + httpx persistent client
    port = _find_free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    deadline = time.perf_counter() + 5.0
    while not server.started and time.perf_counter() < deadline:
        time.sleep(0.02)

    try:
        with httpx.Client(
            base_url=f"http://127.0.0.1:{port}",
            timeout=10.0,
            trust_env=False,
        ) as http_client:
            http_single = measure_latency_distribution(
                lambda: http_client.post("/api/v1/bonds/price", json=payload).raise_for_status(),
                warmup=15,
                iterations=150,
            )
            http_batch_50 = measure_latency_distribution(
                lambda: http_client.post("/api/v1/bonds/price/batch", json=batch_payload).raise_for_status(),
                warmup=5,
                iterations=25,
            )
    finally:
        server.should_exit = True
        thread.join(timeout=3.0)

    return {
        "methodology": (
            "Explicitly separates in-process ASGI TestClient latency from live Uvicorn TCP loopback HTTP latency. "
            "Neither metric represents cross-region WAN network latency."
        ),
        "environment": collect_environment_metadata(),
        "in_process_testclient": {
            "single_bond_price": in_process_single,
            "batch_50_bonds": in_process_batch_50,
        },
        "live_loopback_http_uvicorn": {
            "single_bond_price": http_single,
            "batch_50_bonds": http_batch_50,
        },
    }


if __name__ == "__main__":
    import json

    print(json.dumps(run_api_benchmarks(), indent=2))
