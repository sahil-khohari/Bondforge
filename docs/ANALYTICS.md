# BONDForge — Yield & Bond Analytics Engine

**Module:** `src/bondforge/analytics.py`  
**Phase:** Phase 4 — Parts A–C

---

## 1. Reuse & Non-Duplication Architecture

`analytics.py` directly consumes:
- `schedules.generate_schedule` for contractual cash flows and `ScheduledOptionEvent` metadata,
- `pricing._build_discount_terms`, `pricing._evaluate_pv_decimal`, `pricing.price_from_yield`, `pricing.solve_ytm`, and `pricing.price_from_curve` for valuation,
- `conventions.year_fraction` for stub exercise horizons.

---

## 2. Yield Analytics (`analyze_yields`)

- **YTM:** Reuses safeguarded Newton-Raphson + Brent + 28-digit `Decimal` polish (`solve_ytm`), supporting negative yields and all coupon frequencies/compounding modes.
- **YTC / YTP:** For each future contractual `CALL` or `PUT` event, truncates the schedule at `unadjusted_exercise_date` (prorating stub accrual if exercise falls mid-period), sets principal redemption to `exercise_price`, and solves yield via `solve_ytm`.
  - `ytc = min(call yields)`, `ytp = max(put yields)`.
- **YTW:**
  - Pure callable bonds: `ytw = min(ytm, *call_yields)`.
  - Pure putable bonds: `ytw = max(ytm, *put_yields)` (holder-optimal exercise horizon).
- **Explicit Ambiguity & Scope Rejections:**
  - Simultaneous `CALL` and `PUT` schedules raise `ValidationError` (exercise priority requires an option-adjusted lattice).
  - Amortizing bonds with call/put schedules raise `ValidationError` (ambiguous partial-principal call allocation).
  - No stochastic OAS or interest-rate tree valuation is claimed.

---

## 3. Macaulay Duration (`compute_duration`)

$$D_M = \frac{1}{P}\sum_{i=1}^{n} t_i \cdot PV(CF_i)$$

- $t_i$ is measured strictly from `settlement_date` using the pricing engine's discount terms (preserving ex-dividend coupon exclusions and business-day payment adjustments).
- **Validity of Positive Duration:** Guaranteed when all remaining cash flows $CF_i \ge 0$ and $P > 0$; non-positive PV raises `ValidationError`.
