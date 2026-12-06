# BONDForge — Cash-Flow Schedule Architecture

**Module:** `src/bondforge/schedules.py`  
**Phase:** Phase 2 — Advanced Schedule Generator

---

## 1. Public Entry Points

- `generate_schedule(term_sheet, *, calendar=None, custom_calendars=None, fixings=None) -> BondSchedule`
- `generate_cashflows(term_sheet, *, calendar=None, custom_calendars=None, fixings=None) -> tuple[CashFlow, ...]`

Every generated `CashFlow` records:
- `accrual_start`, `accrual_end` (contractual accrual boundaries)
- `unadjusted_payment_date`, `payment_date` (`adjusted_payment_date` property)
- `reference_start`, `reference_end` (notional regular period for `ACT/ACT_ICMA`)
- `accrual_year_fraction`, `coupon_rate`, `coupon_amount`
- `principal_amount`, `total_amount`, `remaining_principal`
- `is_stub`, `ex_dividend_date`, `fixing_date`, `reference_index_rate`

---

## 2. Supported Coupon & Schedule Structures

### 2.1 Frequencies & Generation Rules
- Frequencies: `ANNUAL (1)`, `SEMI_ANNUAL (2)`, `QUARTERLY (4)`, `MONTHLY (12)`, `AT_MATURITY (0)`.
- **Stub Placement (`StubRule`):**
  - `BACKWARD`: steps backward from `penultimate_coupon_date` / `maturity_date`; unaligned remainder forms a front stub.
  - `FORWARD`: steps forward from `first_coupon_date` / `issue_date`; unaligned remainder forms a back stub.
- **Explicit Short & Long Stubs:**
  - Setting `first_coupon_date` produces an explicit short or long first stub.
  - Setting `penultimate_coupon_date` produces an explicit short or long final stub.
- **End-of-Month (`end_of_month=True`):** Preserves month-end alignment across 28/29/30/31-day months (e.g., Feb 29 leap year $\leftrightarrow$ Aug 31 $\leftrightarrow$ Feb 28).
- **Adjusted Payment vs. Unadjusted Accrual:** When `adjust_accrual_dates=False` (standard bond market convention), payment dates roll via `BusinessDayConvention` while accrual dates stay unadjusted so coupon interest is unaffected by weekend shifts.

### 2.2 Step-Up Coupons (`CouponType.STEP_UP`)
- Supports ordered `step_schedule` transitions `(effective_date, coupon_rate)`.
- **Intra-Period Transitions:** When a step `effective_date` falls strictly inside `(accrual_start, accrual_end)`, the engine splits the accrual span at each transition date, computes exact sub-period interest, sums them, and reports the effective weighted rate on `CashFlow` (matched identically by `compute_accrued_interest`).

### 2.3 Floating-Rate Coupons (`CouponType.FLOATING`)
- Computes `fixing_date = shift_business_days(accrual_start, -fixing_lag_days, calendar)`.
- Resolves observed index rate strictly from externally supplied `fixings: Mapping[date, Decimal]` (or `term_sheet.floating_index_rate` only when `fixings is None`).
- Applies `coupon_rate = clamp(index_rate + spread, floor_rate, cap_rate)`.
- **No Speculative Forecasting:** Missing fixings raise `ValidationError` immediately.

### 2.4 Amortizing Bonds
- Validates `sum(principal_amount) == face_value` at `BondTermSheet` construction (`INV-3`).
- Reduces `remaining_principal` after each scheduled principal payment; computes each coupon strictly on the period's active `remaining_principal`.
- Mid-period amortization dates split the enclosing coupon period cleanly so principal is never double-counted and accrual balances match.

### 2.5 Ex-Coupon / Ex-Dividend Periods
- When `ex_dividend_days > 0`, `ex_dividend_date = shift_business_days(payment_date, -ex_dividend_days, calendar)`.
- During `[ex_dividend_date, payment_date)`, `pricing.py` marks `is_ex_dividend=True`, excludes the upcoming coupon cash flow from buyer PV (retaining any principal repayment), and computes negative accrued interest $\text{AI} = -F_{\text{rem}} \cdot c \cdot \text{DCF}(d_s, d_{\text{accrual\_end}})$ so clean price stays continuous across the ex-dividend boundary.

### 2.6 Callable & Putable Events
- Preserves validated call/put events on `BondSchedule.option_events` with both `unadjusted_exercise_date` and `adjusted_exercise_date`.
- **Scope Boundary:** Phase 2 records contractual option schedule metadata only and explicitly does not claim stochastic option-adjusted valuation (OAS/lattice pricing).

---

## 3. Known Limitations & Trade-Offs

1. **Fixed vs. DCF Coupon Calculation:** Coupon amounts use `remaining_principal * rate * accrual_year_fraction` universally across all conventions (exact match to `1/m` on `30/360_*` and `ACT/ACT_ICMA` regular periods, and continuous accrual reconciliation on `ACT/365F` / `ACT/360`).
2. **Compound / PIK / Index-Linked Bonds:** Payment-in-kind capitalizing coupons and inflation-indexed principal uplifts are out of scope in Phase 2.
3. **Forward Curve FRN Projection:** Requires external `fixings` (Phase 3 yield/forward curves will supply forward index projections cleanly without altering Phase 2 strict missing-fixing rejection).
