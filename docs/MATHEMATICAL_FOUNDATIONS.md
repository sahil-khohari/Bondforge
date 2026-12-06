# BONDForge — Mathematical Foundations

**Project:** BONDForge  
**Phase:** Phase 0 — Mathematical Formulation (No implementation code)

Every mathematical model below defines all variables, underlying assumptions, applicable conventions, and numerical edge cases required for deterministic implementation.

---

## 1. Day-Count Fractions $\text{DCF}(d_1, d_2)$

Let $d_1 = (Y_1, M_1, D_1)$ and $d_2 = (Y_2, M_2, D_2)$ be calendar dates with $d_1 \le d_2$.

- **`ACT/365F` (Actual/365 Fixed):**
  $$\text{DCF}(d_1, d_2) = \frac{\text{days}(d_1, d_2)}{365}$$
- **`ACT/360`:**
  $$\text{DCF}(d_1, d_2) = \frac{\text{days}(d_1, d_2)}{360}$$
- **`ACT/ACT ISDA`:** Splits calendar span into days falling in non-leap years ($L_{\text{no}}$) and leap years ($L_{\text{yes}}$):
  $$\text{DCF}(d_1, d_2) = \frac{L_{\text{no}}(d_1, d_2)}{365} + \frac{L_{\text{yes}}(d_1, d_2)}{366}$$
- **`ACT/ACT ICMA` (Bond Basis):** Requires reference coupon period $[r_1, r_2]$ and frequency $m \in \{1, 2, 4, 12\}$:
  $$\text{DCF}(d_1, d_2; r_1, r_2, m) = \frac{\text{days}(d_1, d_2)}{m \cdot \text{days}(r_1, r_2)}$$
  *(For long stub periods or multi-period spans extending outside $[r_1, r_2]$, ICMA Rule 251 steps notional quasi-periods $[q_k, q_{k+1}]$ of length $12/m$ months from $[r_1, r_2]$ and sums $\sum_k \frac{\text{overlap\_days}(d_1, d_2, q_k, q_{k+1})}{m \cdot \text{days}(q_k, q_{k+1})}$.)*
- **`30/360 US` (NASD Bond Basis):**
  1. If $d_1$ is last day of February and $d_2$ is last day of February: $D_2' = 30$.
  2. If $d_1$ is last day of February: $D_1' = 30$.
  3. If $D_2 = 31$ and $D_1' \in \{30, 31\}$: $D_2' = 30$.
  4. If $D_1 = 31$: $D_1' = 30$.
  $$\text{DCF}(d_1, d_2) = \frac{360(Y_2 - Y_1) + 30(M_2 - M_1) + (D_2' - D_1')}{360}$$
- **`30E/360` (Eurobond Basis):** Clamp $D_1' = \min(D_1, 30)$ and $D_2' = \min(D_2, 30)$, then apply the same linear day formula over $360$.
- **`30E/360 ISDA` (2006 ISDA §4.16(h)):**
  1. If $D_1 = 31$ or $d_1$ is the last day of February: $D_1' = 30$.
  2. If $D_2 = 31$ or ($d_2$ is the last day of February and $d_2 \neq d_{\text{maturity}}$): $D_2' = 30$.
  *(Apply the same 360-day linear numerator with $(D_2' - D_1')$.)*

**Edge Cases:**
- $d_1 = d_2 \implies \text{DCF} = 0$.
- $d_2 < d_1 \implies$ raise `ValidationError` (negative date spans rejected unless explicitly computing negative ex-dividend offsets via swapped ordered arguments).
- Feb 28 vs. Feb 29 transitions on non-leap vs. leap years.

---

## 2. Accrued Interest & Clean/Dirty Reconciliation

**Variables:**
- $F_{\text{rem}}$: Outstanding principal at settlement date $d_s$.
- $c$: Annualized coupon rate active for the current accrual period $[d_{\text{prev}}, d_{\text{next}}]$.
- $m$: Coupon payments per year.

**Standard (Cum-Dividend Settlement):**
$$AI = F_{\text{rem}} \cdot c \cdot \text{DCF}(d_{\text{prev}}, d_s)$$
*(For `ACT/ACT ICMA`, $AI = F_{\text{rem}} \cdot \frac{c}{m} \cdot \frac{\text{days}(d_{\text{prev}}, d_s)}{\text{days}(d_{\text{prev}}, d_{\text{next}})}$, which guarantees $AI$ hits exact periodic coupon $\frac{F_{\text{rem}} c}{m}$ as $d_s \to d_{\text{next}}$.)*

**Ex-Dividend (Shut Period) Settlement:**
If $d_s \ge d_{\text{ex}}$ (where $d_{\text{ex}}$ is $k$ business/calendar days before $d_{\text{next}}$), the seller retains the upcoming coupon and the upcoming coupon cash flow is excluded from buyer's PV:
$$AI = - F_{\text{rem}} \cdot c \cdot \text{DCF}(d_s, d_{\text{next}})$$

**Clean/Dirty Reconciliation Invariant:**
$$P_{\text{clean}} = P_{\text{dirty}} - AI$$

**Edge Cases:**
- $d_s = d_{\text{prev}}$ or $d_s = d_{\text{issue}} \implies AI = 0$ and $P_{\text{clean}} = P_{\text{dirty}}$.
- Stub periods: accrual period denominator must follow the notional regular quasi-period under ICMA rather than stub length to prevent artificial accrual spikes.

---

## 3. Cash-Flow Discounting & Bond Valuation

Let remaining cash flows strictly after $d_s$ (excluding any ex-dividend coupon if $d_s \ge d_{\text{ex}}$) be $\{(d_i, CF_i)\}_{i=1}^{n}$, where $CF_i = \text{Coupon}_i + \text{Principal}_i$.

### 3.1 Flat-Yield Valuation (Street / ICMA Periodic Compounding)
Let $y$ be the annualized yield compounded at frequency $m$, and $t_i$ be the periodic time exponent from settlement:
- On an exact coupon boundary ($k = 1, \dots, n$ periods remaining): $m \cdot t_i = i$.
- Between coupon dates, let $w = m \cdot \text{DCF}(d_s, d_{\text{next}})$ be the fractional remaining current period ($0 < w \le 1$):
  - **Standard Street / ICMA Formula:**
    $$P_{\text{dirty}}(y) = \sum_{i=1}^{n} \frac{CF_i}{\left(1 + \frac{y}{m}\right)^{w + i - 1}}$$
  - **Actual-Day Fractional Formula (used when arbitrary irregular/amortizing schedules break constant period spacing):**
    $$P_{\text{dirty}}(y) = \sum_{i=1}^{n} \frac{CF_i}{\left(1 + \frac{y}{m}\right)^{m \cdot \text{DCF}(d_s, d_i)}}$$
*(Both are supported and explicitly tagged in pricing metadata so irregular schedules remain exact while regular schedules match street/QuantLib convention.)*

### 3.2 Yield-Curve Valuation & Settlement Normalization
Given a curve with valuation date $d_{\text{val}}$ and discount factor function $DF(d_{\text{val}} \to d)$:
1. **Settlement Normalization** (for $d_s \ge d_{\text{val}}$):
   $$DF_{\text{settle}}(d_s \to d_i) = \frac{DF(d_{\text{val}} \to d_i)}{DF(d_{\text{val}} \to d_s)}$$
2. **Optional Additive Continuous Credit Spread ($s$):**
   $$DF_s(d_s \to d_i) = DF_{\text{settle}}(d_s \to d_i) \cdot e^{-s \cdot \text{DCF}_{\text{curve}}(d_s, d_i)}$$
3. **Dirty & Clean Price:**
   $$P_{\text{dirty}} = \sum_{i=1}^{n} CF_i \cdot DF_s(d_s \to d_i), \qquad P_{\text{clean}} = P_{\text{dirty}} - AI$$

### 3.3 Yield Curve Conversions, Interpolation & Forward Rates
1. **Zero Rate $\leftrightarrow$ Discount Factor Conversions:**
   - Continuous: $DF(t) = e^{-r t}$, $r = -\frac{\ln DF(t)}{t}$.
   - Periodic ($m \ge 1$): $DF(t) = \left(1 + \frac{r}{m}\right)^{-mt}$, $r = m\left(DF(t)^{-1/(mt)} - 1\right)$.
2. **Deposit Discounting ($t = \tau$):** $DF(T) = \frac{1}{1 + r_{\text{dep}} \cdot \tau}$.
3. **Interpolation ($t_a < t < t_b$):**
   - Log-Linear DF: $\ln DF(t) = \ln DF(t_a) + \frac{t - t_a}{t_b - t_a}\left(\ln DF(t_b) - \ln DF(t_a)\right)$.
   - Linear Zero: $z(t) = z(t_a) + \frac{t - t_a}{t_b - t_a}\left(z(t_b) - z(t_a)\right)$, then mapped to $DF(t)$.
4. **Flat-Forward Extrapolation:**
   - Short end ($0 < t < t_1$): $f_0 = -\frac{\ln DF(t_1)}{t_1}$, $DF(t) = e^{-f_0 t}$.
   - Long end ($t > t_n$): $f_{\text{last}} = -\frac{\ln DF(t_n) - \ln DF(t_{n-1})}{t_n - t_{n-1}}$, $DF(t) = DF(t_n) e^{-f_{\text{last}}(t - t_n)}$.
5. **Forward Rates over $[d_1, d_2]$ ($\tau = \text{DCF}(d_1, d_2) > 0$, $R = \frac{DF(d_1)}{DF(d_2)}$):**
   - Simple: $F_{\text{simple}} = \frac{R - 1}{\tau}$
   - Periodic ($m$): $F_m = m\left(R^{1/(m\tau)} - 1\right)$
   - Continuous: $F_c = \frac{\ln R}{\tau}$

**Edge Cases:**
- Domain singularity: $1 + \frac{y}{m} \le 0 \iff y \le -m$ causes division by zero / complex fractional powers; rejected explicitly.
- Matured bond ($n = 0$ remaining flows): $P_{\text{dirty}} = 0$.
- Negative forward rates or inverted curves causing $DF(T_b) > DF(T_a)$: valid in negative-rate regimes if $DF > 0$, but non-positive $DF \le 0$ raises `CurveArbitrageError`.

---

## 4. Yield-to-Maturity (YTM) & Yield-to-Worst (YTW) Root Finding

Given target dirty price $P_{\text{target}} = P_{\text{clean, target}} + AI$, find $y^*$ such that:
$$f(y) = P_{\text{dirty}}(y) - P_{\text{target}} = 0$$

### Safeguarded Solver Algorithm
1. **Analytical Derivative for Newton-Raphson:**
   $$f'(y) = \frac{d P_{\text{dirty}}}{dy} = -\sum_{i=1}^{n} \frac{e_i}{m} \cdot CF_i \cdot \left(1 + \frac{y}{m}\right)^{-(e_i + 1)}$$
   where $e_i$ is the period exponent ($w + i - 1$ or $m \cdot t_i$).
2. **Safeguard Rule:** Start from current-yield initial guess $y_0 = \frac{c \cdot F}{P_{\text{target}}}$. At each iteration, accept the Newton step $y_{k+1} = y_k - f(y_k)/f'(y_k)$ **only if** $y_{k+1}$ remains strictly inside active bracket $[y_{\text{low}}, y_{\text{high}}]$ and reduces $|f(y)|$; otherwise fall back to **Brent's method** (`scipy.optimize.brentq`) over bracket $[-0.99m, 10.0]$.
3. **Convergence Criterion:** $|f(y^*)| \le 10^{-11} \cdot \frac{F}{100}$ and $|y_{k+1} - y_k| \le 10^{-12}$.
4. **Yield-to-Worst (Callable/Putable):** Evaluate $\text{YTM}$ (to maturity) and $\text{YTC}_k$ (truncating schedule at each call date $d_k$ with call price $K_k$):
   $$\text{YTW} = \min\left(\text{YTM},\ \min_{d_k > d_s} \text{YTC}_k\right)$$

**Edge Cases:**
- $P_{\text{target}} \le 0$ or $P_{\text{target}} > \sum CF_i \cdot (1 - 0.99)^{-e_i}$ (unachievable price): raise `ConvergenceError`.
- $P_{\text{target}} > \sum CF_i$: implies **negative yield** ($y^* < 0$); solver must widen lower bracket down toward $-0.99m$ rather than clamping at $0$.
- Near-maturity ($e_1 \ll 1$): huge $f'(y)$ magnitude; handled cleanly by bracket fallback.

---

## 5. Duration, DV01 & Convexity

Let $PV_i = CF_i \left(1 + \frac{y}{m}\right)^{-e_i}$ and $P = P_{\text{dirty}} = \sum_{i=1}^n PV_i$ (assuming $P > 0$):

- **Macaulay Duration (years):**
  $$D_{\text{Mac}} = \frac{1}{P} \sum_{i=1}^{n} t_i \cdot PV_i, \qquad t_i = \frac{e_i}{m}$$
- **Modified Duration (years):**
  - Periodic nominal ($m \ge 1$): $D_{\text{Mod}} = \frac{D_{\text{Mac}}}{1 + \frac{y}{m}}$
  - Continuous compounding: $D_{\text{Mod}} = -\frac{1}{P}\frac{\partial P}{\partial y} = D_{\text{Mac}}$
- **DV01 / PV01 (Currency drop per +1 bp = $10^{-4}$ yield rise):**
  $$\text{DV01}_{\text{analytic}} = D_{\text{Mod}} \cdot P \cdot 10^{-4}, \qquad \text{DV01}_{\text{central}} = \frac{P(y - 10^{-4}) - P(y + 10^{-4})}{2}$$
- **Convexity ($\text{years}^2$):**
  - Periodic nominal ($m \ge 1$):
    $$C = \frac{1}{P} \sum_{i=1}^{n} \frac{CF_i \cdot t_i \left(t_i + \frac{1}{m}\right)}{\left(1 + \frac{y}{m}\right)^{m t_i + 2}}$$
  - Continuous compounding:
    $$C = \frac{1}{P} \sum_{i=1}^{n} CF_i \cdot t_i^2 \cdot e^{-y t_i}$$
- **Taylor Price-Change Approximation:**
  $$\frac{\Delta P}{P} \approx -D_{\text{Mod}} \Delta y + \frac{1}{2} C (\Delta y)^2$$
- **Curve-Based Effective Duration & Effective Convexity (Parallel Zero-Curve Shift $\pm \Delta y$):**
  $$D_{\text{eff}} = \frac{P_{\text{down}} - P_{\text{up}}}{2 \cdot P_0 \cdot \Delta y}, \qquad C_{\text{eff}} = \frac{P_{\text{down}} + P_{\text{up}} - 2 P_0}{P_0 \cdot (\Delta y)^2}$$

**Edge Cases:**
- Zero-coupon bond: $D_{\text{Mac}} = T$ exactly.
- Floating-rate note (resetting at next coupon date $t_1$): effective interest-rate duration is bounded near $t_1$, NOT final maturity $T$ (crucial distinction vs. fixed-rate bonds!).

---

## 6. Price Elasticity of Demand (Implemented in `demand.py`)

Economic price elasticity of demand is estimated strictly from observed `(price, quantity)` pairs—never inferred from bond duration or convexity:

1. **Midpoint Arc Elasticity:**
   $$E = \frac{(Q_2 - Q_1) / \frac{Q_1 + Q_2}{2}}{(P_2 - P_1) / \frac{P_1 + P_2}{2}}$$
   *(Guards $P_1, P_2 > 0$, $Q_1, Q_2 \ge 0$, identical units, and rejects $P_1 = P_2$ or $Q_1 + Q_2 = 0$.)*
2. **Empirical Log-Log OLS Regression:**
   $$\ln(Q) = \alpha + \beta \ln(P) + \varepsilon$$
   *(Requires $P, Q > 0$, $n \ge \min\_\text{observations} \ge 3$, and $\text{Var}(\ln P) > 0$; reports $\hat{\beta}$, $SE(\hat{\beta})$, Student-$t$ confidence intervals, $R^2$, adjusted $R^2$, residual standard error, and out-of-sample holdout RMSE/MAPE diagnostics.)*

---

## 7. Numerical Precision Policy

- **Single-Bond Accounting Mode:** Uses Python `decimal.Decimal` (`prec = 28`) during cash-flow generation, accrual, and settlement reconciliation; quantizes *only* final currency display/settlement amounts (`ROUND_HALF_EVEN`), never intermediate discount factors.
- **High-Throughput Batch Mode:** Uses IEEE-754 `numpy.float64` (`~15–17` significant decimal digits) for vectorized schedule evaluation and portfolio scenario matrices, verified in tests to agree with `Decimal` mode within $\le 10^{-11}$ per 100 face value.
