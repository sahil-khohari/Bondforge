# BONDForge — Yield Curve Engine & Curve-Based Pricing

**Modules:** `src/bondforge/yield_curve.py`, `src/bondforge/pricing.py` (`price_from_curve`)  
**Phase:** Phase 3 — Parts B–H

---

## 1. Curve Representations & Models

- `CurveNode`: `(maturity_date, year_fraction, zero_rate, discount_factor, source_instrument_id)`
- `CurveMetadata`: Explicitly captures `curve_id`, `currency`, `valuation_date`, `day_count`, `compounding`, `compounding_frequency`, `interpolation`, `extrapolation`, `snapshot_id`, and `provenance`.
- `CurveConstructionConfig`: Separates mathematical configuration from configurable arbitrage policies (`allow_negative_rates`, `enforce_monotone_discount`, `min_discount_factor`, `max_discount_factor`).
- `ZeroRateCurve`, `DiscountFactorCurve`, and unified `YieldCurve`.

*(Note: `ACT/ACT_ICMA` is rejected on yield curves because it requires bond-specific coupon reference periods.)*

---

## 2. Rate $\leftrightarrow$ Discount Factor Conversions (28-Digit `Decimal`)

- **Continuous Compounding:**
  $$DF(t) = \exp(-r \cdot t), \qquad r = -\frac{\ln DF(t)}{t}$$
- **Periodic Compounding ($m \ge 1$, including Annual $m=1$):**
  $$DF(t) = \left(1 + \frac{r}{m}\right)^{-m t}, \qquad r = m \left(DF(t)^{-\frac{1}{m t}} - 1\right)$$

**Worked Numerical Example:**  
For $r = 0.08$ semi-annual ($m = 2$) at $t = 2.5$ years:
$$DF(2.5) = (1 + 0.04)^{-5} = 1.04^{-5} \approx 0.821927106759...$$
Inverting $DF(2.5)$ recovers $r = 2 \cdot (0.821927106759^{-1/5} - 1) = 0.08$ to $< 10^{-24}$.

---

## 3. Interpolation & Extrapolation

| Policy | Behavior | Notes |
| :--- | :--- | :--- |
| `LINEAR_ZERO` | $z(t) = z_a + \frac{t - t_a}{t_b - t_a}(z_b - z_a)$, then converted to $DF(t)$. | Preserves piecewise-linear zero curve under the curve's compounding basis. |
| `LOG_LINEAR_DF` | $\ln DF(t) = \ln DF_a + \frac{t - t_a}{t_b - t_a}(\ln DF_b - \ln DF_a)$. | Yields piecewise-constant continuous forward rates across segments; strictly positive $DF$. |
| `ExtrapolationPolicy.NONE` | Raises `ValidationError` for $0 < t < t_1$ or $t > t_n$. | Prevents silent nearest-node clamping. |
| `ExtrapolationPolicy.FLAT_FORWARD` | Short-end uses $f_0 = -\frac{\ln DF_1}{t_1}$; long-end uses $f_{\text{last}} = -\frac{\ln DF_n - \ln DF_{n-1}}{t_n - t_{n-1}}$. | $C^0$ continuous in $DF(t)$ across endpoints. |

---

## 4. Forward Rates

Given $d_{\text{val}} \le d_1 < d_2$, $DF_1 = DF(d_1)$, $DF_2 = DF(d_2)$, and $\tau = \text{DCF}(d_1, d_2)$:
- **Simple:** $F_{\text{simple}} = \frac{1}{\tau}\left(\frac{DF_1}{DF_2} - 1\right)$
- **Periodic ($m$):** $F_m = m \left[\left(\frac{DF_1}{DF_2}\right)^{\frac{1}{m \tau}} - 1\right]$
- **Continuous:** $F_c = \frac{\ln(DF_1 / DF_2)}{\tau}$

**Worked Example:** If $DF(1\text{Y}) = 0.95$, $DF(2\text{Y}) = 0.89$, and $\tau = 1.0$ (`ACT/365F`):
- $F_c = \ln(0.95 / 0.89) \approx 0.06523265...$ ($6.5233\%$)
- $F_{\text{simple}} = 0.95/0.89 - 1 \approx 0.06741573...$ ($6.7416\%$)
- $F_2 = 2((0.95/0.89)^{0.5} - 1) \approx 0.06631671...$ ($6.6317\%$)

---

## 5. Validation vs. Arbitrage Separation

- **Mathematical Validity (`ValidationError`):** Duplicate or non-monotone maturities, $t \le 0$, $DF \le 0$, `1 + r/m <= 0`, non-finite numbers, and zero-rate/DF mismatches (`> 1e-10`).
- **Configurable Arbitrage / Market Consistency (`CurveArbitrageError`):**
  - Negative interest rates ($r < 0$ / $DF > 1$) are **valid mathematically** when `allow_negative_rates=True`, and raise `CurveArbitrageError` when `allow_negative_rates=False`.
  - Increasing discount factors ($DF_{k+1} > DF_k$, i.e., negative forward rates) raise `CurveArbitrageError` when `enforce_monotone_discount=True`.

---

## 6. Curve-Based Bond Pricing (`price_from_curve`)

1. Enforces currency parity (`term_sheet.currency == curve.metadata.currency`) and `settlement_date >= curve.metadata.valuation_date`.
2. Normalizes discount factors from curve valuation date to bond settlement date:
   $$DF_{\text{settle}}(d_s \to d_i) = \frac{DF(d_{\text{val}} \to d_i)}{DF(d_{\text{val}} \to d_s)}$$
3. Optionally applies continuous credit spread $e^{-s \cdot t_{s,i}}$.
4. Discounts future buyer-entitled cash flows from `schedules.py` (preserving ex-dividend exclusion) and reconciles `clean_price = dirty_price - accrued_interest` with `ytm=None`.

### Known Limitations
- `build_curve_from_snapshot` currently supports homogeneous `ZERO_RATE`, `DISCOUNT_FACTOR`, and single-period `DEPOSIT_RATE` ($DF = \frac{1}{1 + r \tau}$) snapshots; multi-instrument coupon par-swap bootstrapping is explicitly rejected with `ValidationError`.
- Curve-based pricing uses static deterministic discounting (no stochastic OAS/hull-white lattice).
