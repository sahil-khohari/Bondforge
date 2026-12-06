# BONDForge — Risk Metrics, Convexity & Sensitivity

**Module:** `src/bondforge/analytics.py`  
**Phase:** Phase 4 — Parts D–H

---

## 1. Modified Duration (`compute_duration`)

- **Periodic Nominal Compounding ($m \ge 1$):**
  $$D_{\text{mod}} = \frac{D_M}{1 + y/m} \qquad (\text{domain: } 1 + y/m > 0)$$
- **Continuous Compounding:**
  $$P(y) = \sum_i CF_i e^{-y t_i} \implies -\frac{1}{P}\frac{dP}{dy} = D_M \implies D_{\text{mod}} = D_M$$
  *(Never applies the periodic $(1 + y/m)$ divisor under continuous compounding.)*

---

## 2. Convexity (`compute_convexity`)

- **Periodic Nominal Compounding ($m \ge 1$):**
  $$C = \frac{1}{P}\sum_{i=1}^{n} \frac{CF_i \cdot t_i \cdot (t_i + 1/m)}{(1 + y/m)^{m t_i + 2}}$$
- **Continuous Compounding:**
  $$C = \frac{1}{P}\sum_{i=1}^{n} CF_i \cdot t_i^2 \cdot e^{-y t_i}$$

---

## 3. DV01 & PV01 (`compute_dv01_pv01`)

- **Quote Unit:** Explicitly reported in currency units per bond `face_value` (e.g., per `100` or `1000` notional).
- **Sign Convention:** Positive DV01/PV01 denotes the currency price decrease for a `+1 bp` (`+0.0001`) parallel yield increase.
- **Analytic vs. Central Bump:**
  $$\text{DV01}_{\text{analytic}} = D_{\text{mod}} \cdot P \cdot 10^{-4}, \qquad \text{DV01}_{\text{bump}} = \frac{P(y - h) - P(y + h)}{2}, \quad h = 10^{-4}$$
  Under flat-yield valuation, `pv01` equals the central 1 bp parallel-shift `dv01_central_bump`.

---

## 4. Yield-Shock Sensitivity Matrix (`analyze_yield_sensitivity`)

Evaluates configurable shocks (default `[-100, -50, -25, 0, +25, +50, +100]` bps), comparing exact `price_from_yield` repricing against:
- First-order approximation: $\Delta P_1 = -D_{\text{mod}} \cdot P_0 \cdot \Delta y$
- Second-order approximation: $\Delta P_2 = \left(-D_{\text{mod}} \Delta y + \frac{1}{2} C (\Delta y)^2\right) P_0$

---

## 5. Curve-Based Effective Risk (`compute_curve_effective_risk`)

Applies uniform parallel shifts $\pm \Delta y$ to all zero-rate nodes of a `YieldCurve` (preserving curve day-count, compounding, interpolation, extrapolation, and settlement-date normalization via `price_from_curve`):
$$D_{\text{eff}} = \frac{P_{\text{down}} - P_{\text{up}}}{2 \cdot P_0 \cdot \Delta y}, \qquad C_{\text{eff}} = \frac{P_{\text{down}} + P_{\text{up}} - 2P_0}{P_0 \cdot (\Delta y)^2}$$
- Explicitly distinct from flat-yield Modified Duration and distinct from single-tenor key-rate shifts.
- Unsupported cases: single-node key-rate duration vectors and stochastic OAS effective duration are deferred/not claimed here.
