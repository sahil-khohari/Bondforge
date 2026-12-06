# BONDForge — Implementation Roadmap & Execution Plan

**Project:** BONDForge  
**Hard Cutoff:** Sunday, December 6, 2026 — 5:00 PM IST  
**Phase:** Phase 0 — Roadmap Planning (No implementation code)

---

## 1. Phase Dependency Graph

```mermaid
flowchart LR
    P1["Phase 1\nCore Domain Models & Math Pricer"] --> P2["Phase 2\nFinancial Conventions & Schedules"]
    P2 --> P3["Phase 3\nMarket Data & Yield Curve"]
    P3 --> P4["Phase 4\nAnalytics & Elasticity"]
    P4 --> P5["Phase 5\nCLI, FastAPI & Lightweight UI"]
    P4 --> P6["Phase 6\nVectorized Batch, Invariants & Benchmarks"]
    P5 --> P7["Phase 7\nDocker, Docs, SUBMISSION.md & Git Freeze"]
    P6 --> P7
```

---

## 2. Independent Implementation Phases

### Phase 1 — Core Domain Models & Basic Math Pricer
- **Deliverables:** `pyproject.toml`, `uv.lock`, `src/bondforge/models.py`, initial `src/bondforge/pricing.py` (flat-YTM clean/dirty pricing & safeguarded YTM solver), `tests/test_pricing.py`.
- **Exit Criteria:** Validation errors fail loudly; fixed-rate and zero-coupon pricing passes round-trip YTM inversion parity ($\le 10^{-10}$).

### Phase 2 — Financial Convention & Schedule Engine
- **Dependencies:** Phase 1 domain schemas.
- **Deliverables:** `src/bondforge/conventions.py` (`ACT/ACT ISDA`, `ACT/ACT ICMA`, `ACT/360`, `ACT/365F`, `30/360 US`, `30E/360`, business-day rollers, calendars), `src/bondforge/schedules.py` (regular, short/long stubs, step-up, floating, amortizing, call/put schedules, ex-dividend windows), `tests/test_conventions.py`, `tests/test_schedules.py`.
- **Exit Criteria:** Leap-year, Feb 28/29, 31st-of-month, stub accrual, and principal-conservation tests pass 100%.

### Phase 3 — Market Data & Yield Curve Engine
- **Dependencies:** Phase 2 DCF & date handling.
- **Deliverables:** `src/bondforge/market_data.py`, `src/bondforge/yield_curve.py` (par-to-zero bootstrapping, log-linear DF + monotone cubic interpolation, credit spreads, arbitrage checks), `tests/test_yield_curve.py`.
- **Exit Criteria:** Bootstrapped curve reprices all benchmark par bonds back to `100.0` within $10^{-10}$; negative DF inputs rejected.

### Phase 4 — Advanced Bond Analytics & Price Elasticity
- **Dependencies:** Phases 1–3.
- **Deliverables:** `src/bondforge/analytics.py` (Macaulay/Modified Duration, DV01, Convexity, Key-Rate Durations), `src/bondforge/elasticity.py` (parametric demand curves + duration-coupled yield elasticity + discrete bid-ladder clearing), `tests/test_analytics.py`, `tests/test_elasticity.py`.
- **Exit Criteria:** Analytical Greeks match central finite differences; elasticity clearing respects target bounds & negative slope invariants.

### Phase 5 — Backend API, CLI Runner & Lightweight Dashboard
- **Dependencies:** Phases 1–4.
- **Deliverables:** `data/*.json` realistic sample datasets, `src/bondforge/cli.py` (one-command evaluation pipeline), `src/bondforge/api.py` (FastAPI endpoints), `src/bondforge/static/index.html` (interactive visualizer for price/yield curve, cash flows, and demand clearing).
- **Exit Criteria:** `make run` completes full sample pipeline end-to-end with formatted summary; `make serve` renders UI cleanly.

### Phase 6 — Vectorized Throughput, Property Testing & Benchmarks
- **Dependencies:** Phases 1–5.
- **Deliverables:** `src/bondforge/batch.py` (NumPy vectorized pricer), `tests/test_invariants.py` (`Hypothesis` property-based tests + multi-threaded determinism checks), latency (`p50`/`p95`/`p99`) and throughput benchmarks recorded directly from test runs.
- **Exit Criteria:** `Decimal` vs. `NumPy` batch parity verified; all 10 system invariants pass under randomized stress tests; exact benchmark metrics captured for `SUBMISSION.md`.

### Phase 7 — Dockerization, Documentation & Commit Freeze
- **Dependencies:** Phases 1–6.
- **Deliverables:** `Dockerfile`, `Makefile`, `README.md`, `SUBMISSION.md` (strict `<= 800` words including mandatory AI Assistance Audit Log), clean `docker build` + `docker run` timing check (`< 3 min`), Git commit SHA freeze before **5:00 PM IST**.
- **Exit Criteria:** Fresh container build + run passes cleanly with zero manual intervention; Git SHA frozen and ready for submission.

---

## 3. Time-Boxed Execution Schedule (Today: 12:40 PM – 5:00 PM IST)

| Window (IST) | Target Phase | Buffer & Scope Rule |
| :--- | :--- | :--- |
| **12:40 – 1:25 PM** | Phase 1 + Phase 2 | Prioritize exact DCF, schedules, clean/dirty/AI, and safeguarded YTM solver. |
| **1:25 – 2:05 PM** | Phase 3 | Curve bootstrapping, DF interpolation, curve-based pricing. |
| **2:05 – 2:50 PM** | Phase 4 | Duration, DV01, Convexity, KRD, and Price Elasticity (parametric + bid ladder). |
| **2:50 – 3:35 PM** | Phase 6 | Vectorized batch engine, Hypothesis invariants, latency & throughput benchmarks. |
| **3:35 – 4:15 PM** | Phase 5 | `cli.py`, FastAPI endpoints, lightweight static dashboard (`index.html`). |
| **4:15 – 4:45 PM** | Phase 7 | `Dockerfile`, `Makefile`, `README.md`, `SUBMISSION.md` (with verified metrics). |
| **4:45 – 5:00 PM** | Final Freeze | Clean Docker build + run test, final `git commit`, verify SHA before 5:00 PM IST. |

*Risk Mitigation (Cut-Line):* By running **Phase 6 (Invariants & Benchmarks) before Phase 5 UI polish**, even if time gets tight around 4:00 PM, the core engine, 35% invariant suite, 20% empirical benchmarks, and CLI/API contract are already 100% tested and submittable.
