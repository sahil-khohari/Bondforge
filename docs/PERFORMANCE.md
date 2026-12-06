# BONDForge — Performance Profiling & Benchmark Report

**Environment (Measured):**
- **OS / CPU:** `macOS-27.2.1-arm64` (`10` cores)
- **Python:** `3.13.14` (`pydantic 2.14.4`, `numpy 2.5.5`, `scipy 1.18.1`, `fastapi 0.165.2`)
- **Workloads:** Explicitly **synthetic** fixed-income term sheets and yield curves (`benchmarks/results.json`).

---

## 1. Profile-Guided Optimizations (Baseline vs. Optimized, Uninstrumented 500× Loop)

Initial `cProfile` profiling on `200` `price_from_yield` + `200` `price_from_curve` calls (`0.162s`, `329,401` function calls) revealed three dominant bottlenecks:
1. `generate_schedule` (`35.8%`), including `24,000` `calendar.monthrange` / `calendar.weekday` calls inside `add_months` & `is_end_of_month`.
2. `_evaluate_pv_decimal` (`30.9%`), executing `Decimal.__pow__` separately for every coupon flow.
3. `YieldCurve.discount_factor` (`29.0%`), recomputing `Decimal.ln()` `2,800` times on immutable curve nodes and linearly scanning `nodes`.

| Optimization | Original (500×) | Optimized (500×) | Numerical Parity | Worth Retaining? |
| :--- | :--- | :--- | :--- | :--- |
| Fast integer `_days_in_month` + recurrence `DF_k = DF_{k-1} / base` in `pricing.py` | `160.08 ms` (`3,123.4 bonds/s`) | `38.60 ms` (`12,954.4 bonds/s`, **4.15×**) | Exact within `< 1e-24` (`Decimal` prec=28) | **Yes** |
| Precomputed `_ln_dfs`, O(1) `_maturity_map`, and O(log N) `bisect_right` on `YieldCurve` | `145.89 ms` (`3,427.3 bonds/s`) | `54.35 ms` (`9,199.9 bonds/s`, **2.68×**) | Bit-identical `Decimal` output | **Yes** |

---

## 2. Measured Percentile & Throughput Benchmarks (`benchmarks/results.json`)

*(Note: `benchmarks/run_all.py` runs with Python `tracemalloc` active during iteration loops to measure peak traced memory; raw uninstrumented core throughput is ~3–7× higher as shown in Section 1.)*

### Core & Curve Pricing (`benchmark_core.py`)
| Benchmark | Iterations (Warmup) | p50 (ms) | p95 (ms) | p99 (ms) | Throughput (ops/s) | Peak Mem (KB) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| YTM 5Y Semi-Annual (`30/360_US`) | 500 (30) | `0.576` | `0.620` | `0.682` | `1,715.8` | `41.8` |
| YTM 5Y Monthly (`ACT/365F`) | 300 (20) | `2.673` | `2.777` | `2.797` | `372.5` | `140.4` |
| YTM 30Y Semi-Annual (`ACT/ACT_ICMA`) | 250 (20) | `4.575` | `4.654` | `4.699` | `218.7` | `139.7` |
| Curve 5-Node (`LOG_LINEAR_DF`) | 500 (30) | `0.759` | `0.811` | `0.853` | `1,307.8` | `39.3` |
| Curve 25-Node (`LOG_LINEAR_DF`) | 500 (30) | `0.838` | `1.763` | `1.991` | `1,090.0` | `39.3` |
| Curve 100-Node (`LOG_LINEAR_DF`) | 300 (20) | `0.831` | `0.895` | `0.939` | `1,195.5` | `32.1` |
| Curve 25-Node (`LINEAR_ZERO`) | 300 (20) | `0.860` | `0.892` | `0.947` | `1,159.5` | `32.1` |
| Duration (5Y) | 300 (20) | `0.871` | `0.916` | `0.955` | `1,143.2` | `35.4` |
| Convexity (5Y) | 300 (20) | `0.883` | `0.921` | `0.968` | `1,128.4` | `35.3` |
| DV01 Analytic + Bump (5Y) | 200 (20) | `1.179` | `1.242` | `1.266` | `845.6` | `33.0` |
| Sensitivity 7 Shocks (5Y) | 100 (10) | `2.458` | `2.540` | `2.566` | `406.5` | `46.9` |
| Curve Effective Risk (5Y) | 100 (10) | `5.729` | `5.808` | `5.900` | `174.5` | `116.9` |

### Batch Pricing: Sequential vs. Bounded Threads (`benchmark_batch.py`)
| Batch Size | Sequential p50 / Effective bonds/s | Parallel (4 workers) p50 / bonds/s | Parallel (8 workers) p50 / bonds/s |
| :--- | :--- | :--- | :--- |
| **Small (25)** | `19.38 ms` / `1,283.2` | `20.35 ms` / `1,229.0` | `20.46 ms` / `1,222.7` |
| **Medium (100)** | `78.80 ms` / `1,269.1` | `81.17 ms` / `1,228.0` | `82.67 ms` / `1,172.4` |
| **Large (500)** | `400.62 ms` / `1,247.8` | `405.15 ms` / `1,233.8` | `410.65 ms` / `1,218.8` |

**Empirical Finding:** Under CPython's GIL, CPU-bound `Decimal` batches run **~1–4% faster sequentially** than via `ThreadPoolExecutor`, avoiding thread synchronization and higher traced memory (`1,264 KB` vs. `1,981 KB` at 500 items). `SEQUENTIAL` is therefore the default `BatchExecutionMode`.

### API Transport Breakdown (`benchmark_api.py`)
| Layer | Endpoint | p50 (ms) | p95 (ms) | p99 (ms) | Throughput |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **In-Process ASGI (`TestClient`)** | `POST /api/v1/bonds/price` | `2.578` | `2.822` | `2.922` | `383.5 req/s` |
| **In-Process ASGI (`TestClient`)** | `POST /api/v1/bonds/price/batch` (50) | `38.903` | `39.094` | `39.398` | `25.7 batches/s` |
| **Live Loopback HTTP (`Uvicorn`)** | `POST /api/v1/bonds/price` | `1.831` | `1.982` | `2.113` | `541.2 req/s` |
| **Live Loopback HTTP (`Uvicorn`)** | `POST /api/v1/bonds/price/batch` (50) | `36.575` | `38.104` | `42.593` | `27.1 batches/s` |

*(Neither in-process ASGI nor loopback HTTP represents cross-region production WAN latency.)*
