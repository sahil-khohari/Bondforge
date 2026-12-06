# BONDForge Benchmarks

All benchmarks use **explicitly synthetic** fixed-income workloads and measure warm-up-excluded monotonic timings via `time.perf_counter_ns` plus memory allocations via `tracemalloc`.

## Running Benchmarks

From the repository root:
```bash
PYTHONPATH=. uv run python -m benchmarks.run_all
```

Individual suites:
```bash
PYTHONPATH=. uv run python -m benchmarks.benchmark_core
PYTHONPATH=. uv run python -m benchmarks.benchmark_batch
PYTHONPATH=. uv run python -m benchmarks.benchmark_api
```

## Methodology Notes
- **Core pricing (`benchmark_core.py`):** Measures pure Python/Decimal valuation, curve lookup/interpolation, and risk analytics with zero HTTP or Pydantic JSON serialization overhead.
- **Batch pricing (`benchmark_batch.py`):** Compares `SEQUENTIAL` vs. `PARALLEL` (`4` and `8` threads) across small (`25`), medium (`100`), and large (`500`) mixed YTM + Curve batches.
- **API latency (`benchmark_api.py`):** Separately reports **in-process ASGI TestClient** timings vs. **live local Uvicorn TCP loopback HTTP** timings—never presenting in-process calls as production network latency.
- Machine-readable outputs from the latest run are stored in `benchmarks/results.json`.
