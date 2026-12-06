# BONDForge — Day-Count Conventions & Holiday Calendars

**Modules:** `src/bondforge/conventions.py`, `src/bondforge/calendars.py`  
**Phase:** Phase 2 — Financial Convention Engine

---

## 1. Unified Interface

```python
year_fraction(
    start_date: date,
    end_date: date,
    convention: DayCountConvention | str,
    **reference_parameters,
) -> Decimal
```

- Returns a high-precision `Decimal` (28-digit local context).
- Raises `ValidationError` if `end_date < start_date`, if `convention` is unknown, or if required `ACT/ACT_ICMA` parameters (`frequency`, `ref_start`, `ref_end`) are missing or invalid.
- **Zero Silent Substitution:** Never falls back from `ACT/ACT_ICMA` to `ACT/365F` or from an unknown `calendar_id` to a default country calendar.

---

## 2. Implemented Day-Count Conventions

| Convention | Enum Value | Mathematical Formula / Rule | Required Reference Params | Edge Conditions |
| :--- | :--- | :--- | :--- | :--- |
| **ACT/365 Fixed** | `ACT/365F` | $\frac{\text{days}(d_1, d_2)}{365}$ | None | Leap years still divide by `365` (full leap year = `366/365`). |
| **ACT/360** | `ACT/360` | $\frac{\text{days}(d_1, d_2)}{360}$ | None | Standard money-market/FRN basis; full year > `1.0`. |
| **ACT/ACT ISDA** | `ACT/ACT_ISDA` | $\sum_{y} \frac{\text{days}_y(d_1, d_2)}{366 \text{ if isleap}(y) \text{ else } 365}$ | None | Splits Dec 31 $\to$ Jan 1 & cross-year spans across leap vs. non-leap years. |
| **ACT/ACT ICMA** | `ACT/ACT_ICMA` | $\sum_k \frac{\text{overlap\_days}(d_1, d_2, q_k, q_{k+1})}{m \cdot \text{days}(q_k, q_{k+1})}$ | `frequency`, `ref_start`, `ref_end` (optional `end_of_month`) | Handles short stubs (single period) and long stubs / multi-period spans via ICMA Rule 251 notional quasi-periods. |
| **30/360 US (NASD)** | `30/360_US` | $\frac{360\Delta Y + 30\Delta M + (D_2' - D_1')}{360}$ | None | Feb EOM on `d1` maps to `30`; `d2` Feb EOM maps to `30` if `d1` is also Feb EOM; `D2=31` maps to `30` iff `D1' in {30, 31}`. |
| **30E/360 (Eurobond)** | `30E/360` | $D_1' = \min(D_1, 30),\ D_2' = \min(D_2, 30)$ | None | February EOM (`28`/`29`) is **not** adjusted to `30`. |
| **30E/360 ISDA** | `30E/360_ISDA` | $D_1' = 30$ if `31` or Feb EOM; $D_2' = 30$ if `31` or (Feb EOM and not maturity) | Optional `maturity_date` or `is_maturity` | Preserves actual Feb `28`/`29` on `d2` only when `d2` is the bond's final maturity date. |

---

## 3. Holiday Calendars & Business-Day Rolling (`calendars.py`)

- **No Hardcoded National Holidays:** Only two neutral baselines are built in:
  - `NONE`: zero weekends, zero holidays (exact unadjusted calendar-day behavior).
  - `WEEKENDS`: Saturday (`5`) and Sunday (`6`) weekends, zero market holidays.
- **Custom Configuration:** `build_calendar(calendar_id, holidays, weekend_days)` creates immutable `HolidayCalendar` definitions supporting arbitrary holiday lists and custom weekend indices (e.g., `{4, 5}` for Fri–Sat markets).
- **Roll Conventions (`adjust_date`):**
  - `UNADJUSTED`: returns `d` unchanged.
  - `FOLLOWING`: rolls forward `+1` day until `is_business_day`.
  - `PRECEDING`: rolls backward `-1` day until `is_business_day`.
  - `MODIFIED_FOLLOWING`: rolls forward; if the rolled date crosses into a different month (`rolled.month != d.month`), rolls backward (`PRECEDING`) from `d` instead (handling consecutive month-end holidays).

---

## 4. Design Trade-Offs & Unsupported Cases

1. **Explicit `calendar` injection vs. hidden global registry:** `BondTermSheet.calendar_id` defaults to `"NONE"`, and callers pass custom `HolidayCalendar` mappings explicitly so unit runs and Docker evaluation never rely on mutable global state or external calendar downloads.
2. **Unsupported Conventions:** Non-standard variants (`ACT/365L`, `BUS/252` Brazilian business-day basis, `NL/365`) are intentionally excluded rather than approximated and fail loudly with `ValidationError`.
3. **All-weekend rejection:** Calendars marking all 7 weekdays as weekends are rejected at construction time (`ValidationError`).
