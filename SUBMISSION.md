Submission Header: Problem 1 – High-Precision Bond Pricing Engine  
Candidate Name: [PENDING: Candidate Full Name]  
Institution & Roll Identifier: [PENDING: Institution Name | Roll Number]  
GitHub Repository Link: https://github.com/sahil-khohari/Bondforge  
Target Commit Hash: 5bc1edaafdc8c53ac68c09e163aceda3bd7da00b (implementation freeze; docs-only SHA follows in Git log)

### 1. Problem Definition
Institutional debt platforms require deterministic, audit-traceable bond pricing without binary floating-point drift. **BONDForge** solves fixed-income valuation across heterogeneous term-sheet conventions, day-count fractions, payment calendars, yield curves, interest-rate sensitivities, and empirical price elasticity of demand while enforcing strict mathematical invariants and explicit failure boundaries.

### 2. Solution Approach with Use Case
A treasury or fixed-income desk submits a bond term sheet, settlement date, and either a target yield/price or a market snapshot. First, `conventions.py`, `calendars.py`, and `schedules.py` generate chronological cash flows, adjusted payment dates, and reference periods. Next, `pricing.py` or `yield_curve.py` computes clean/dirty price, accrued interest, or safeguarded YTM/YTC/YTW. Finally, `analytics.py` produces duration, convexity, DV01/PV01, and shock matrices, while `demand.py` estimates economic price elasticity strictly from observed price-quantity datasets.

**Key Decision Trade-Off:** Selected a modular single-process Python (`Decimal`) + FastAPI + React monolith over microservices and PostgreSQL to eliminate RPC serialization overhead, keep Docker single-container, and achieve `<3 min` build/startup compliance.

### 3. User Interface Design
The React 19 + Vite + Tailwind CSS dark-navy terminal (`frontend/`) provides six focused workspaces: **Overview** (KPIs & audit log), **Bond Pricing & Results** (term-sheet inputs, demo presets, full-precision outputs, YTM/YTC/YTP/YTW solver), **Cash Flows** (sticky-header schedule table), **Yield Curve** (zero/DF SVG plots & forwards), **Risk Analytics** (Greeks & shock matrix charts), and **Demand Analytics** (arc/OLS diagnostics, explicit unavailability states, and synthetic-data labelling). All calculations execute solely in the Python backend.

### 4. System Architecture & Technical Approach
- **Financial Formulation:** Settlement-anchored discounting ($P_{\text{dirty}} = \sum CF_i \cdot DF_i$), clean/dirty parity ($P_{\text{clean}} = P_{\text{dirty}} - AI$), and settlement-normalized curve discounting ($DF(d_s \to d_i) = DF(d_{\text{val}} \to d_i)/DF(d_{\text{val}} \to d_s)$).
- **Pricing & Solver:** 28-digit `Decimal` (`localcontext`) core; safeguarded Newton-Raphson + `scipy.optimize.brentq` + `Decimal` polish in `solve_ytm`, supporting negative yields and 30-year schedules without float overflow.
- **Conventions & Schedules:** Seven day-count rules (`ACT/365F`, `ACT/360`, `ACT/ACT_ISDA`, Rule-251 `ACT/ACT_ICMA`, `30/360_US`, `30E/360`, `30E/360_ISDA`), configurable `HolidayCalendar`s, stubs, `STEP_UP`, `FLOATING` (external fixings), `AMORTIZING`, ex-dividend shut windows, and option metadata.
- **Curves & Analytics:** Immutable `MarketSnapshot` (SHA-256 hash, staleness checks), `LINEAR_ZERO` & `LOG_LINEAR_DF`, `NONE`/`FLAT_FORWARD` extrapolation, simple/periodic/continuous forwards, separate `ValidationError` vs. `CurveArbitrageError`, distinct periodic vs. continuous Modified Duration/Convexity, DV01/PV01, parallel curve risk, and decoupled log-log OLS demand estimation (`demand.py`).

### 5. Invariants, Concurrency & Edge Conditions
Verified via `pytest` + `Hypothesis`: bit-identical determinism across `1–32` `ThreadPoolExecutor` workers and concurrent FastAPI requests, clean/dirty reconciliation (`<1e-24` unquantized, exact when quantized), principal conservation, YTM round-trips (`<=1e-10`), analytic vs. finite-difference Duration (`<=1e-7`) and Convexity (`<=1e-5`), positive `DF(t)`, strict rejection of invalid dates/missing fixings/ambiguous options, and `100–1,000` stress workloads (`<50 MB` peak traced memory).

### 6. Empirical Benchmarks & Performance Metrics
Measured on `macOS-27.2.1-arm64` (10 cores, Python `3.13.14`, `pydantic 2.14.4`, `numpy 2.5.5`, `scipy 1.18.1`, synthetic payloads in `benchmarks/results.json`):
- **Uninstrumented Core 500× (5Y SA):** YTM **`12,954.4 bonds/s`** (`38.60 ms`, `4.15×` over `160.08 ms` baseline); Curve **`9,199.9 bonds/s`** (`54.35 ms`, `2.68×` over `145.89 ms`).
- **`tracemalloc`-Instrumented Core:** YTM 5Y `p50/p95/p99` = `0.576/0.620/0.682 ms`; Curve 5-node `p50=0.759 ms` vs. 100-node `p50=0.831 ms`.
- **Batch (`price_batch`, 500 mixed bonds):** Sequential **`1,247.8 bonds/s`** (`p50=400.62 ms`) vs. 8 threads `1,218.8 bonds/s` (`p50=410.65 ms`).
- **API Latency:** In-process ASGI `p50=2.578 ms` (`383.5 req/s`); live Uvicorn loopback HTTP `p50=1.831 ms`, `p99=2.113 ms` (`541.2 req/s`).

### 7. Trade-Off Analysis & Scalability Limits
Using 28-digit `Decimal` eliminates IEEE-754 drift at the cost of CPython bytecode overhead vs. `float64`. Because `Decimal` holds the GIL, sequential batching beats `ThreadPoolExecutor` by `~1–4%`. Precomputing `_ln_dfs` and `bisect_right` stabilized curve lookup to $O(\log N)$. At **10× scale**, primary bottlenecks are pure-Python `Decimal`/Pydantic allocation, GIL serialization, and synchronous `AuditStore` locking—remediated via `ProcessPoolExecutor` or a `PyO3`/Rust fixed-point kernel, immutable schedule caching, and async audit queues.

### 8. AI Assistance Audit Log
- **Tools Used:** Google Antigravity coding assistant for phased architecture design, Python/React implementation, test scaffolding, and profiling analysis.
- **Documented Bug & Diagnosis:** During Phase 5 integration testing (`test_api_cashflows_and_invalid_pricing_requests`), FastAPI's `RequestValidationError` handler crashed with `pydantic_core.PydanticSerializationError: Unable to serialize unknown type: <class 'ValueError'>` because `exc.errors()` embedded a raw `ValueError` object inside `err["ctx"]["error"]`, which failed `model_dump(mode="json")`.
- **Fix & Verification:** Added `_sanitize_errors` in `src/bondforge/api.py` extracting stringified `loc`, `msg`, and `type` fields; independently verified across all `157` passing `pytest` tests and production Vite build.
