# BONDForge — System Architecture & Technical Decisions

**Project:** BONDForge  
**Phase:** Phase 0 — Architecture & Repository Plan (No implementation code)

---

## 1. High-Level Modular Architecture

BONDForge is designed as a **stateless, modular financial monolith** with a clean separation between domain models, deterministic math kernels, vectorized batch throughput, and thin transport layers (CLI + FastAPI).

```mermaid
flowchart TB
    subgraph Transport["Thin Interface Layer"]
        CLI["CLI & Evaluation Runner\n(make run)"]
        API["FastAPI + Static Dashboard\n(make serve)"]
    end

    subgraph Core["Deterministic Core Library (src/bondforge)"]
        MOD["models.py\n(Term Sheets, Quotes, Results)"]
        CONV["conventions.py\n(DCF, Calendars, Roll Rules)"]
        SCH["schedules.py\n(Cash-Flow Generator)"]
        MD["market_data.py\n(Quote Ingestion & Validation)"]
        YC["yield_curve.py\n(Bootstrapping & Interpolation)"]
        PR["pricing.py\n(Decimal Pricer + YTM/YTW Solver)"]
        ANA["analytics.py\n(Duration, DV01, Convexity, KRD)"]
        EL["elasticity.py\n(Demand Curves & Book Clearing)"]
        BAT["batch.py\n(Vectorized NumPy Engine)"]
    end

    CLI --> PR
    CLI --> BAT
    API --> PR
    API --> ANA
    API --> EL

    PR --> MOD
    PR --> CONV
    PR --> SCH
    PR --> YC
    YC --> MD
    YC --> CONV
    SCH --> CONV
    SCH --> MOD
    ANA --> PR
    EL --> PR
    EL --> ANA
    BAT --> SCH
    BAT --> YC
```

---

## 2. Component Responsibilities & Data Flow

1. **Bond Domain Models (`models.py`)**
   - Immutable Pydantic v2 schemas (`frozen=True`) for `BondTermSheet`, `AmortizationEntry`, `OptionEvent`, `CashFlow`, `MarketSnapshot`, `PricingRequest`, `PricingResult`, `AnalyticsResult`, and `ElasticityResult`.
   - Enforces structural invariants at construction time (`maturity_date > issue_date`, valid enumerations, finite values).
2. **Day-Count & Calendar Engine (`conventions.py`)**
   - Pure functions computing `year_fraction(start, end, convention, ref_start, ref_end, freq)` and `adjust_date(date, roll_rule, calendar)`.
   - Zero global mutable state; calendars passed explicitly or looked up from immutable built-in definitions.
3. **Cash-Flow Schedule Generator (`schedules.py`)**
   - Converts `BondTermSheet` + `Calendar` into immutable tuple of `CashFlow` entries covering regular periods, short/long first/last stubs, step-up coupons, FRN projection, amortizing principal schedules, and ex-dividend shut flags.
4. **Market Data Engine (`market_data.py`)**
   - Validates and normalizes benchmark par yields, zero rates, discount quotes, and credit spread tables; rejects duplicate/non-increasing tenors or invalid quotes.
5. **Yield Curve Engine (`yield_curve.py`)**
   - Bootstraps par curve quotes into discount factors $DF(T_k)$, builds interpolators (log-linear DF, monotone cubic zero), and verifies curve sanity ($DF(0)=1$, $DF(t) > 0$).
6. **Bond Pricing Engine (`pricing.py`)**
   - Computes Accrued Interest, Dirty Price, Clean Price (flat-YTM and curve-based), and solves YTM / YTC / YTW via Newton-Raphson + Brent fallback.
   - Runs in exact `Decimal` precision mode (`prec=28`) with trace metadata recording conventions used.
7. **Advanced Analytics Engine (`analytics.py`)**
   - Computes Macaulay Duration, Modified Duration, DV01, Convexity, Effective Duration/Convexity, and Key-Rate Durations under curve shifts.
8. **Price Elasticity Engine (`elasticity.py`)**
   - Evaluates parametric constant-elasticity & yield-anchored logistic demand curves (coupling duration to demand elasticity) plus discrete primary book-building clearing.
9. **Vectorized Batch Engine (`batch.py`)**
   - Compiles schedule arrays into contiguous `NumPy` `float64` structures to evaluate thousands of bonds or yield shocks simultaneously with minimal Python interpreter overhead.
10. **API, CLI & Benchmark Suite (`cli.py`, `api.py`, `benchmarks/`)**
    - `cli.py`: One-command entry point executing end-to-end sample valuation, invariant verification, and latency/throughput profiling cleanly inside `< 3 minutes`.
    - `api.py`: Thin FastAPI endpoints + static HTML/JS dashboard for live inspection and interactive scenario testing during technical defense.

### Request Data Flow (Single Valuation)
`Input JSON` $\to$ `Pydantic Validation` $\to$ `Convention & Calendar Resolution` $\to$ `Schedule Generation` $\to$ `Discount Curve / YTM Solver` $\to$ `Clean/Dirty/AI + Greeks + Optional Elasticity` $\to$ `Structured Result + Provenance Hash`.

---

## 3. Technology Stack Evaluation

| Technology | Decision | Architectural Rationale |
| :--- | :--- | :--- |
| **Python 3.13 + `uv`** | **Essential (Core)** | Native `decimal.Decimal` precision, rapid iteration before 5:00 PM IST, deterministic dependency resolution via `uv.lock`. |
| **Pydantic v2** | **Essential** | Fast Rust-backed schema validation (`pydantic-core`), strict type enforcement, self-documenting API contracts. |
| **NumPy** | **Essential** | Contiguous `float64` vectorized batch pricing and curve shock matrices (eliminates Python loop bottlenecks). |
| **SciPy (`brentq`)** | **Essential** | Battle-tested C-backed Brent root finder as divergence fallback for extreme/negative-yield YTM inversion. |
| **Pytest + Hypothesis** | **Essential** | Parameterized unit/edge-case tests + property-based invariant fuzzing across randomized bond parameters. |
| **FastAPI + Uvicorn** | **Essential (Thin)** | Lightweight async REST endpoints and static UI serving; zero impact on core library purity. |
| **Docker + Makefile** | **Essential** | Guarantees Yubi's one-command reproducible container execution (`make run` / `docker run`). |
| **React + Vite** | **Deferred** | Replaced by a clean single-file HTML/Canvas/Vanilla JS dashboard served directly by FastAPI. Avoids Node build steps and dual-runtime bloat in Docker. |
| **PostgreSQL** | **Deferred** | Avoids multi-container orchestration and migration race conditions under the 5:00 PM deadline. Traceability handled via structured run outputs (optional local SQLite/JSONL store behind a clean repository abstraction). |
| **Microservices** | **Rejected** | Splitting pricer, curve engine, and analytics over HTTP adds serialization/network latency on hot loops with zero benefit at single-node evaluation scale. |

---

## 4. Key Architectural Trade-Offs (For Technical Defense)

1. **`Decimal` Precision vs. `float64` Vectorized Speed:**
   - Pure `Decimal` prevents binary rounding drift in settlement cash accounting, but is ~20–50× slower per operation than `NumPy float64`.
   - *Resolution:* Dual-path design—`pricing.py` guarantees `Decimal` accounting parity for individual term-sheet/settlement calculations, while `batch.py` packs large portfolios into vectorized `float64` matrices and is cross-checked against `Decimal` in invariant tests.
2. **Monolithic Modular Library vs. Microservices:**
   - Keeping all engines in-process eliminates IPC/JSON serialization overhead (`~ms` per hop $\to$ `~µs` function calls) while preserving clean module boundaries so any module can be extracted later.
3. **Pure Stateless Functions vs. Implicit Global Market State:**
   - Passing `MarketSnapshot` and `Calendar` explicitly into every pricing call slightly increases argument verbosity, **but** guarantees thread safety, determinism, and zero cross-request cache corruption under concurrent load.

---

## 5. Planned Repository Structure (Yubi Submission Schema)

```text
/Users/sahil_khohari/Programs/Yubi/
├── README.md                    # Architecture overview, setup, and single-command `make run`
├── SUBMISSION.md                # Technical write-up (strict <= 800 words, 8 required sections)
├── Dockerfile                   # Reproducible offline-safe container pinning Python + uv.lock
├── Makefile                     # `make run`, `make test`, `make bench`, `make serve`
├── pyproject.toml               # Strict dependency specifications
├── uv.lock                      # Locked dependency graph
├── docs/                        # Phase 0 design documentation
│   ├── REQUIREMENTS.md
│   ├── DOMAIN_NOTES.md
│   ├── MATHEMATICAL_FOUNDATIONS.md
│   ├── ARCHITECTURE.md
│   └── IMPLEMENTATION_ROADMAP.md
├── data/                        # Sample evaluation term sheets, curves, and demand books
│   ├── sample_bonds.json
│   ├── market_data.json
│   └── demand_books.json
├── src/
│   └── bondforge/
│       ├── __init__.py
│       ├── models.py
│       ├── conventions.py
│       ├── schedules.py
│       ├── market_data.py
│       ├── yield_curve.py
│       ├── pricing.py
│       ├── analytics.py
│       ├── elasticity.py
│       ├── batch.py
│       ├── cli.py
│       ├── api.py
│       └── static/
│           └── index.html
└── tests/
    ├── test_conventions.py
    ├── test_schedules.py
    ├── test_yield_curve.py
    ├── test_pricing.py
    ├── test_analytics.py
    ├── test_elasticity.py
    └── test_invariants.py
```
