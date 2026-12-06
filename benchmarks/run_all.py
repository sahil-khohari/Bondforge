"""Execute all reproducible BONDForge benchmarks and save output to benchmarks/results.json."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from benchmarks.benchmark_api import run_api_benchmarks
from benchmarks.benchmark_batch import run_batch_benchmarks
from benchmarks.benchmark_core import run_core_benchmarks


def main() -> None:
    results = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "synthetic_workload_notice": "All benchmark payloads are explicitly synthetic workloads.",
        "core": run_core_benchmarks(),
        "batch": run_batch_benchmarks(),
        "api": run_api_benchmarks(),
    }
    out_path = Path(__file__).resolve().parent / "results.json"
    out_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote benchmark results to {out_path}")


if __name__ == "__main__":
    main()
