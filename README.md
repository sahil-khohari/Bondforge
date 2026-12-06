# BONDForge — High-Precision Bond Pricing & Analytics Engine

**Challenge:** Yubi Engineering Campus Challenge  
**Problem Statement Identifier:** **Problem 1 – High-Precision Bond Pricing Engine**

BONDForge is a deterministic, full-stack fixed-income valuation, yield-curve, risk analytics, and empirical demand elasticity platform. It pairs a 28-digit fixed-point `Decimal` financial calculation core with a FastAPI REST service and an institutional React + Vite + Tailwind CSS dashboard served from a single reproducible container.

---

## 1. Problem Definition & Key Features

Fixed-income marketplaces require bit-reproducible pricing across heterogeneous term-sheet conventions, day-count fractions, payment calendars, yield curves, and order-book demand dynamics without floating-point settlement drift.

**Key Capabilities:**
- **Deterministic Pricing & Inverse Solving:** Clean/dirty price, accrued interest, flat-YTM valuation, safeguarded Newton-Raphson + Brent + `Decimal` polish `solve_ytm`, and settlement-normalized `price_from_curve`.
- **Day-Count & Calendar Engine:** `ACT/365F`, `ACT/360`, `ACT/ACT_ISDA`, `ACT/ACT_ICMA` (ICMA Rule 251 quasi-periods), `30/360_US`, `30E/360`, `30E/360_ISDA`, configurable `HolidayCalendar`s, and `UNADJUSTED`/`FOLLOWING`/`MODIFIED_FOLLOWING`/`PRECEDING` rolling.
- **Complex Term Sheets:** `FIXED`, `ZERO_COUPON`, `STEP_UP` (including intra-period rate splits), `FLOATING` (external fixings, lag, spread/floor/cap), `AMORTIZING` schedules, short/long front & back stubs, `ex_dividend_days` shut periods, and call/put event metadata.
- **Market Data & Yield Curves:** Immutable JSON/CSV `MarketSnapshot` ingestion with SHA-256 hashes and staleness guards; `YieldCurve` (`LINEAR_ZERO`, `LOG_LINEAR_DF`, `NONE` vs. `FLAT_FORWARD` extrapolation, simple/periodic/continuous forwards, configurable arbitrage validation).
- **Risk & Demand Analytics:** YTM/YTC/YTP/YTW, Macaulay & Modified Duration (periodic vs. continuous), Convexity, Analytic & Central-Bump DV01/PV01, configurable yield-shock matrices, Curve Effective Risk, and isolated economic price elasticity (`demand.py`: midpoint arc elasticity & log-log OLS regression).
- **Batch Engine & Full-Stack Terminal:** Sequential and bounded-parallel `price_batch` (`PARTIAL` / `ALL_OR_NOTHING`), calculation `AuditStore`, and dark-navy React dashboard with zero client-side pricing math.

---

## 2. System Architecture

```mermaid
flowchart TB
    UI["React + Vite + Tailwind UI\n(Served by FastAPI in Production)"] -->|REST JSON /api/v1| API["FastAPI Layer\n(api.py, api_models.py, api_services.py)"]
    CLI["CLI Smoke Runner\n(python -m bondforge.cli)"] --> CORE
    API --> AUDIT["Thread-Safe AuditStore"]
    API --> CORE

    subgraph CORE["Deterministic Core Engine (src/bondforge, Decimal prec=28)"]
        MOD["models.py & exceptions.py"]
        CONV["conventions.py & calendars.py"]
        SCH["schedules.py"]
        CURVE["market_data.py & yield_curve.py"]
        PR["pricing.py & batch.py"]
        ANA["analytics.py & demand.py"]
    end

    PR --> SCH --> CONV --> MOD
    PR --> CURVE --> CONV
    ANA --> PR
```

---

## 3. Mathematical Methodology

- **Discounting & Clean/Dirty Reconciliation:** $P_{\text{dirty}} = \sum_{i} CF_i \cdot DF_i$, $P_{\text{clean}} = P_{\text{dirty}} - AI$ (negative $AI$ and coupon exclusion during ex-dividend shut windows).
- **Curve Normalization:** $DF_{\text{settle}}(d_s \to d_i) = DF(d_{\text{val}} \to d_i) / DF(d_{\text{val}} \to d_s)$ with continuous $e^{-r t}$ and periodic $(1 + r/m)^{-m t}$ conversions.
- **Rate Sensitivities:** $D_{\text{mod}} = D_M / (1 + y/m)$ for periodic vs. $D_M$ for continuous; analytical convexity, central-bump DV01, and parallel-curve effective risk.
- **Price Elasticity of Demand:** Strictly decoupled from duration/convexity; computed only from observed `(price, quantity)` pairs via midpoint arc elasticity and OLS $\ln Q = \alpha + \beta \ln P + \varepsilon$ with Student-$t$ confidence intervals.

See [docs/MATHEMATICAL_FOUNDATIONS.md](docs/MATHEMATICAL_FOUNDATIONS.md) for complete derivations.

---

## 4. Technology Stack & Repository Structure

- **Backend:** Python `3.13`, `uv` (`uv.lock`), FastAPI, Pydantic v2, NumPy, SciPy (`brentq`, `stats.linregress`).
- **Frontend:** React `19`, TypeScript, Vite `6`, Tailwind CSS `4` (`frontend/package-lock.json`).
- **Verification & Packaging:** Pytest, Hypothesis, Uvicorn, HTTPX, multi-stage `Dockerfile`, `Makefile`.

```text
├── Dockerfile                 # Multi-stage Node + uv + non-root Python runtime
├── Makefile                   # One-command `make run`, `make smoke`, `make test`, `make bench`
├── pyproject.toml / uv.lock   # Pinned Python dependencies
├── README.md / SUBMISSION.md  # System documentation & <=800-word challenge report
├── scripts/docker-entrypoint.sh
├── data/                      # Sample bonds, market snapshot, & labelled synthetic demand
├── docs/                      # Architecture, math, conventions, curves, API & scaling docs
├── benchmarks/                # Reproducible core, batch & API benchmarks + results.json
├── src/bondforge/             # Core library, batch engine, CLI, FastAPI & config
├── frontend/                  # React + Vite + Tailwind institutional dashboard
└── tests/                     # Unit, edge-case, concurrency, stress, invariant & API suites
```

---

## 5. Setup, Docker & One-Command Execution

### One-Command Execution (`make run`)
Builds the multi-stage Docker image, runs the deterministic startup smoke evaluation across `data/sample_bonds.json` and `data/sample_market_snapshot.json`, and exposes the dashboard + API at `http://127.0.0.1:8000`:
```bash
make run
```
One-shot local smoke evaluation (no container required):
```bash
make smoke
```
Local full-stack build and server (builds `frontend/dist`, runs smoke evaluation, serves UI + API at `http://127.0.0.1:8000`):
```bash
make local-run
```

### Manual Setup (Backend & Frontend)
```bash
# Backend
uv sync --locked
uv run uvicorn bondforge.api:app --host 127.0.0.1 --port 8000

# Frontend (development server on :5173 proxying /api -> :8000)
cd frontend && npm ci && npm run dev
```
Production static assets (`frontend/dist`) are automatically served at `/` when present (or configured via `BONDFORGE_FRONTEND_DIST`).

---

## 6. API Summary & Sample Request

OpenAPI UI is served at `/docs` and `/openapi.json`. Full specification: [docs/API.md](docs/API.md).
- `GET /api/v1/health`, `GET /api/v1/audit/summary`, `GET /api/v1/demo-datasets`
- `POST /api/v1/bonds/price`, `POST /api/v1/bonds/price/batch`, `POST /api/v1/bonds/yield`, `POST /api/v1/bonds/analytics`, `POST /api/v1/bonds/cashflows`
- `POST /api/v1/market-data/snapshots`, `POST /api/v1/curves/validate`, `POST /api/v1/curves/price`, `POST /api/v1/demand/elasticity`

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/bonds/price \
  -H "Content-Type: application/json" \
  -d '{
    "term_sheet": {
      "bond_id": "YUBI-CORP-2031-8PCT", "face_value": "100", "currency": "INR",
      "issue_date": "2026-01-15", "maturity_date": "2031-01-15",
      "coupon_type": "FIXED", "coupon_rate": "0.08", "frequency": 2, "day_count": "30/360_US"
    },
    "settlement_date": "2026-04-15", "pricing_method": "YTM", "ytm": "0.0785", "compounding": "PERIODIC"
  }'
```

---

## 7. Testing & Benchmark Results

```bash
uv run pytest -v                               # Full backend, invariant, concurrency, stress & API suite
cd frontend && npm ci && npm run build         # Frontend TypeScript & Vite production build
PYTHONPATH=. uv run python -m benchmarks.run_all
```

Observed results (`macOS-27.2.1-arm64`, 10 cores, Python `3.13.14`, synthetic workloads in [benchmarks/results.json](benchmarks/results.json)):
- **Uninstrumented Core 500× Loop (5Y SA):** YTM **`12,954.4 bonds/s`** (`38.60 ms`, `4.15×` speedup over `160.08 ms` baseline); Curve **`9,199.9 bonds/s`** (`54.35 ms`, `2.68×` speedup over `145.89 ms`).
- **`tracemalloc`-Instrumented Core:** YTM 5Y `p50=0.576 ms` / `p99=0.682 ms`; Curve 5-node `p50=0.759 ms` vs. 100-node `p50=0.831 ms`; Batch-500 Sequential `p50=400.62 ms` (`1,247.8 bonds/s`) vs. 8-thread `p50=410.65 ms`.
- **Loopback HTTP (`Uvicorn`):** Single bond `p50=1.831 ms` / `p99=2.113 ms` (`541.2 req/s`); Batch-50 `p50=36.575 ms`.

---

## 8. Known Limitations & Scalability

- **Curve Bootstrapping & Options:** Multi-instrument `PAR_YIELD`/`SWAP` bootstrapping is unimplemented and rejected explicitly; call/put valuation covers deterministic YTC/YTP/YTW (simultaneous `CALL`+`PUT` or `AMORTIZING`+`CALL` yield solving and stochastic OAS lattices are unsupported).
- **Persistence & Data:** Uses bounded in-memory / optional JSONL `AuditStore` (PostgreSQL/Redis deferred); `data/sample_demand_synthetic.json` is explicitly synthetic.
- **10× Scalability:** Under 10× load, CPython's GIL and `Decimal`/Pydantic allocation overhead limit single-process thread scaling; [docs/SCALABILITY.md](docs/SCALABILITY.md) details process-pool / Rust-core (`PyO3`), `Schedule` caching, and async audit ingestion remediations.
