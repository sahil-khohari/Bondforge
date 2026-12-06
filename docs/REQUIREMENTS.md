# BONDForge — Requirements & Engineering Invariants

**Project:** BONDForge (High-Precision Bond Pricing & Analytics Engine)  
**Challenge Track:** Yubi Engineering Campus Challenge — Problem Statement 1  
**Source Specification:** `VIT X Yubi Assignment  (1).pdf`  
**Phase:** Phase 0 — Requirement Analysis & System Design (No implementation code)

---

## 1. Scope Classification: Mandatory vs. Proposed

To maximize correctness and meet the **Sunday, 5:00 PM IST** hard cutoff, requirements are strictly separated into **Assignment-Mandated** vs. **Proposed Enhancements**.

| ID | Capability / Artifact | Classification | Rationale |
| :--- | :--- | :--- | :--- |
| **M-01** | Deterministic, high-throughput bond pricing engine | **Mandatory** | Core problem statement |
| **M-02** | Market data handling (curves, spreads, quotes) | **Mandatory** | Explicitly listed in P1 prompt |
| **M-03** | Complex term-sheet conventions (frequency, coupon types, amortization, calls/puts, business-day rules) | **Mandatory** | Explicitly listed in P1 prompt |
| **M-04** | Day-count fractions (`ACT/ACT`, `ACT/360`, `ACT/365F`, `30/360`, `30E/360`) | **Mandatory** | Explicitly listed in P1 prompt |
| **M-05** | Cash-flow schedule generation (regular & irregular/stub periods) | **Mandatory** | Explicitly listed in P1 prompt |
| **M-06** | Price elasticity of demand modeling | **Mandatory** | Explicitly listed in P1 prompt |
| **M-07** | Repository structure (`README.md`, `SUBMISSION.md` <= 800 words, `Dockerfile`/pinned lockfile, `src/`, `tests/`) | **Mandatory** | Repository Architecture Standards |
| **M-08** | One-command execution (`make run` / `docker run`) completing on sample evaluation data within 3 minutes | **Mandatory** | Non-Negotiable Mandate #1 |
| **M-09** | Strict dependency pinning & reproducible container build | **Mandatory** | Non-Negotiable Mandate #2 |
| **M-10** | Automated unit, edge-case, and invariant verification test suite | **Mandatory** | Non-Negotiable Mandate #3 (35% weight) |
| **M-11** | Dynamic generalization (no hardcoded lookup tables or overfit test fixtures) | **Mandatory** | Non-Negotiable Mandate #4 |
| **P-01** | FastAPI REST service (`POST /price`, `/yield`, `/schedule`, `/elasticity`, `/batch`) | **Proposed** | Clean interactive access & live defense demo |
| **P-02** | Lightweight static HTML/JS dashboard served by FastAPI | **Proposed** | Satisfies UI expectation without React/Node build overhead |
| **P-03** | Vectorized NumPy batch pricing path alongside exact `Decimal` single-bond path | **Proposed** | Proves 20% Performance Optimization pillar with real trade-off data |
| **P-04** | Lightweight local SQLite / JSONL audit log for pricing runs | **Proposed (Optional)** | Traceability without Postgres container overhead |
| **D-01** | Full PostgreSQL database + React/Vite SPA + multi-container Compose | **Deferred** | High setup risk & container overhead under 5:00 PM IST deadline |

---

## 2. Functional Requirements

### FR-1: Term-Sheet Modeling & Strict Validation
- Support canonical, immutable representation of fixed-income instruments:
  - Face/par value, currency, issue date, maturity date, settlement date.
  - Coupon type: `FIXED`, `ZERO_COUPON`, `STEP_UP`, `FLOATING` (reference index + spread + optional floor/cap).
  - Payment frequency (`ANNUAL`, `SEMI_ANNUAL`, `QUARTERLY`, `MONTHLY`, `AT_MATURITY`).
  - Principal redemption structure: `BULLET` and `AMORTIZING` (explicit principal schedule summing to 100% of face).
  - Embedded call/put schedules (call/put date and exercise price).
  - Conventions: day-count convention, business-day roll rule (`UNADJUSTED`, `FOLLOWING`, `MODIFIED_FOLLOWING`, `PRECEDING`), End-of-Month (`EOM`) flag, holiday calendar identifier, ex-dividend / shut-period window days.
- **Validation Mandate:** Reject invalid term sheets at boundary ingestion with structured errors (e.g., `maturity_date <= issue_date`, `settlement_date >= maturity_date`, negative face value, negative payment frequency, amortizing schedule not summing to face value, invalid date ordering).

### FR-2: Day-Count & Calendar Engine
- Compute exact year fractions $\text{DCF}(d_1, d_2)$ for:
  - `30/360_US` (Bond Basis, NASD rules)
  - `30E/360` (Eurobond basis)
  - `ACT/360`
  - `ACT/365F` (Fixed)
  - `ACT/ACT_ISDA` (leap-year split)
  - `ACT/ACT_ICMA` (coupon-period-aware)
- Support business-day adjustment and market holiday calendars (base weekend rule + configurable holiday date sets) plus EOM preservation.

### FR-3: Cash-Flow Schedule Generation
- Generate deterministic, chronologically ordered cash-flow schedules backward from maturity (default) or forward from issue date.
- Handle regular periods, short/long first stubs, short/long last stubs, step-up coupon step dates, floating-rate forward/index projection, amortizing principal paydowns, and ex-dividend shut windows.

### FR-4: Market Data & Yield Curve Engine
- Ingest market snapshots containing benchmark par yields, zero rates, or discount factors indexed by tenor/date, plus credit/liquidity spreads.
- Bootstrap par curves into zero curves / discount factor curves and interpolate smoothly (log-linear on discount factors; monotone convex / cubic interpolation on zero rates).
- Validate curve integrity (positive discount factors, strictly increasing time grid, explicit arbitrage/inversion warnings).

### FR-5: High-Precision Valuation & Yield Solvers
- Compute **Dirty Price**, **Accrued Interest**, and **Clean Price** under:
  - Flat YTM discounting (street/ICMA convention).
  - Full yield-curve discounting ($P_{\text{dirty}} = \sum CF_i \cdot DF(t_i)$).
- Solve inverse pricing (**YTM**, **Yield-to-Call**, **Yield-to-Worst**) from a target clean or dirty price using a safeguarded hybrid **Newton-Raphson + Brent's Method** root solver.
- Support explicit arithmetic precision modes: high-precision `Decimal` (default for single-bond settlement accounting) and vectorized `float64` (batch engine).

### FR-6: Fixed-Income Risk Analytics
- Compute **Macaulay Duration**, **Modified Duration**, **DV01 (PV01)**, **Convexity**, and **Key-Rate Durations** (via curve tenor perturbations).
- Support parallel and non-parallel yield-curve shock scenarios.

### FR-7: Price Elasticity of Demand
- Model economic demand response $Q(P)$ and point/arc price elasticity $\varepsilon_d = \frac{dQ/Q}{dP/P}$ via:
  1. **Parametric Demand Curves** (Constant-Elasticity power curve and Yield/Spread-anchored Logistic curve coupled via duration chain rule), and
  2. **Discrete Primary Book-Building / Bid-Ladder Clearing** (computing clearing price/yield, allocation fill, marginal arc elasticity, and oversubscription ratio for a target issuance size).

### FR-8: Execution, Benchmarking & Auditability
- Single-command pipeline (`make run`) running end-to-end sample portfolio valuation, curve bootstrapping, analytics, elasticity clearing, invariant checks, and latency/throughput benchmarks under 3 minutes.
- Deterministic output reports with full input-assumption provenance (convention IDs, curve snapshot ID, precision mode).

---

## 3. Non-Functional Requirements

| Category | Requirement | Target / Verification Criteria |
| :--- | :--- | :--- |
| **Determinism** | Bit-identical results for identical inputs across runs, worker threads, and OS/container builds. | Verified by repeated-run hash equality in tests (no unseeded RNG, no wall-clock `now()` leakage into pricing). |
| **Numerical Precision** | Exact accounting reconciliation; solver residual tight to industry tolerance. | YTM round-trip $\|P(\text{YTM}(P)) - P\| \le 10^{-10}$ per 100 par; `Decimal` mode exact to 28 significant digits internally, quantized cleanly at settlement output. |
| **Throughput & Latency** | Low single-bond latency + high-throughput portfolio batch mode. | Exact `p50`/`p95`/`p99` latencies and bonds/sec measured empirically on this hardware in Phase 6 (targets: `< 1 ms` single-bond pricing, `>= 50,000` cash-flow/bond evaluations/sec in vectorized batch mode). |
| **Reliability** | Zero silent coercion or `NaN`/`Inf` outputs. | Explicit typed exceptions (`ValidationError`, `ConvergenceError`, `CurveConstructionError`). |
| **Reproducibility** | Offline-capable single Docker container with locked dependencies. | Pinned `pyproject.toml` + `uv.lock`; builds and passes `make run` with zero network calls during execution. |
| **Concurrency Safety** | Safe parallel evaluation across threads/processes. | Pure stateless engine functions; immutable Pydantic/frozen dataclass models. |

---

## 4. Explicit Ambiguities & Unspecified Assumptions Flagged

The assignment PDF leaves several domain specifications open-ended. Rather than silently inventing hidden defaults, **BONDForge flags them explicitly and parameterizes them as inputs**:

1. **External Input Schema / Exchange Protocol:** The PDF does not specify a fixed CSV/JSON file schema or API contract for out-of-sample evaluation.
   - *Design Choice:* Expose clean canonical Pydantic schemas + modular Python/CLI/REST adapters so external evaluation harnesses can import the library directly or pass JSON/CSV files.
2. **Meaning of "Price Elasticity of Demand":** The PDF does not specify whether this refers to primary issuance book-building, secondary-market liquidity slippage, or parametric investor demand curves.
   - *Design Choice:* Implement both a **Parametric Demand Curve module** (explicitly accepting user-supplied elasticity/curve parameters—never fabricated internally) and a **Discrete Bid-Ladder Clearing module** (deriving arc elasticity directly from order-book bids).
3. **Jurisdiction & Market Conventions:** No single market (e.g., Indian G-Sec/NCD under RBI/FIMMDA vs. US Treasury/Corporate under SIFMA vs. Eurobond under ICMA) is specified.
   - *Design Choice:* Support multiple standard day-count, business-day, and ex-dividend conventions parameterized explicitly per term sheet.
4. **Stub Coupon & Yield Compounding Rules:** Long/short stub interest and zero-curve compounding conventions (`ANNUAL`, `SEMI_ANNUAL`, `CONTINUOUS`) vary by desk.
   - *Design Choice:* Require explicit convention fields (with documented standard defaults clearly surfaced in every output trace).
5. **Embedded Option Valuation Scope:** Callable/putable bonds can be priced deterministically (Yield-to-Call / Yield-to-Worst) or stochastically (short-rate trees / OAS).
   - *Design Choice:* Scope the initial implementation strictly to **deterministic YTC/YTP/YTW across call/put schedules**; stochastic interest-rate lattice OAS is flagged as out-of-scope for the initial build.

---

## 5. System & Mathematical Invariants (35% Evaluation Pillar)

Every build must pass automated verification of these non-negotiable invariants:

| Invariant ID | Invariant Statement | Verification Strategy |
| :--- | :--- | :--- |
| **INV-1: Determinism** | $\text{Price}(B, M, C) \equiv \text{Price}(B, M, C)$ across repeated sequential and concurrent calls. | Multi-thread repeatability tests checking exact equality. |
| **INV-2: Clean/Dirty Parity** | $P_{\text{dirty}} = P_{\text{clean}} + AI$ universally, including coupon boundaries and ex-dividend windows. | Unit + property-based tests across all day-count & roll combinations. |
| **INV-3: Principal Conservation** | $\sum_i \text{Principal}_i = F$ for every valid bullet or amortizing schedule. | Schedule conservation checks across stub and amortizing cases. |
| **INV-4: Price-Yield Monotonicity & Positivity** | For $CF_i \ge 0$ (with $\sum CF_i > 0$), $P(y) > 0$ and $y_2 > y_1 \implies P(y_2) < P(y_1)$. | Property-based testing (`Hypothesis`) over randomized valid bonds & yields. |
| **INV-5: YTM Round-Trip Identity** | $\|P_{\text{dirty}}(\text{YTM}(P_{\text{target}})) - P_{\text{target}}\| \le 10^{-10}$. | Randomized inversion tests including extreme discounts, premiums, and negative yields. |
| **INV-6: Greek-Calculus Consistency** | Analytical $D_{\text{Mod}}$ and Convexity match central finite differences of $P(y \pm \Delta y)$ within tolerance. | Finite-difference cross-checks across maturities, coupons, and frequencies. |
| **INV-7: Curve Discount Sanity** | $DF(0) = 1$, $DF(t) > 0$, and par-bootstrapped curve reprices its own input benchmark par bonds to parity ($\le 10^{-10}$). | Bootstrapping round-trip tests + rejection of negative/degenerate discount factors. |
| **INV-8: Call/Put Dominance** | For callable bonds, $\text{YTW} \le \text{YTM}$ and $\text{YTW} = \min(\text{YTM}, \{\text{YTC}_k\})$. | Explicit callable schedule verification tests. |
| **INV-9: Elasticity Sign & Revenue Identity** | For normal downward-sloping demand, $\varepsilon_d \le 0$ and marginal revenue satisfies $\frac{d(PQ)}{dP} = Q(1 + \varepsilon_d)$. | Analytical vs. numerical derivative checks + clearing volume bounds ($0 \le Q_{\text{filled}} \le Q_{\text{target}}$). |
| **INV-10: Fail-Fast Input Boundaries** | Corrupted term sheets, $y \le -m$ singularities, or non-monotone tenors raise explicit typed errors—never `NaN`. | Negative adversarial test suite. |
