# BONDForge — System & Financial Invariants

**Test Suite:** `tests/test_invariants.py`, `tests/test_concurrency.py`, `tests/test_stress.py`, `tests/test_batch.py`  
**Phase:** Phase 6 — Part D

---

## 1. Enforced Invariants & Numerical Tolerances

| Domain | Invariant | Tolerance / Guarantee |
| :--- | :--- | :--- |
| **Pricing** | `dirty_price == clean_price + accrued_interest` | `< 1e-24` unquantized; exact `==` when `quantize_output=True` |
| **Pricing** | Deterministic repeatability across sequential & concurrent runs (`1..32` workers) | Bit-identical (`==`) |
| **Pricing** | YTM round-trip `abs(solve_ytm(price_from_yield(y)).ytm - y)` | `<= 1e-10` (typically `<= 1e-12`) |
| **Cash Flows** | Chronological accrual/payment ordering, non-overlapping periods | Exact (`accrual_end[i-1] == accrual_start[i]`) |
| **Cash Flows** | Principal conservation (`sum(principal_amount) == face_value`) | `<= 1e-9` (exact `==` for standard schedules) |
| **Yield Curves** | Discount factor positivity (`DF(t) > 0`), negative rates permitted unless configured | Exact (`> 0`) |
| **Yield Curves** | Zero-rate $\leftrightarrow$ DF round-trip conversion | `<= 1e-22` |
| **Yield Curves** | Explicit extrapolation enforcement (`NONE` rejects out-of-range dates) | Strict `ValidationError` |
| **Risk** | Analytic Modified Duration matches central finite difference | `<= 1e-7` |
| **Risk** | Analytic Convexity matches central second finite difference | `<= 1e-5` |
| **Risk** | Analytic DV01 matches 1 bp central-bump DV01 | `<= 1e-5` |
| **API / Batch** | Direct engine vs. REST endpoint exact numerical parity | Exact (`Decimal` equality) |
| **API / Batch** | Ordered batch outcomes `[0..N-1]`, no missing/duplicate items | Exact index conservation |

---

## 2. Guarded Domain Assumptions

- **Monotonicity Scope:** Price-yield inverse monotonicity ($\partial P / \partial y < 0$) and positive duration hold strictly for instruments with non-negative future cash flows (`CF_i >= 0`, `P > 0`). Instruments with negative cash-flow legs or unusual option structures are not subjected to universal monotonicity assertions.
- **No Silent Clamping:** Invalid dates, non-finite inputs, missing fixings, duplicate snapshot instruments, and oversized batches fail loudly via typed exceptions (`ValidationError`, `ConvergenceError`, `CurveArbitrageError`).
