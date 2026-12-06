# BONDForge — Financial Domain Analysis & Conceptual Map

**Project:** BONDForge  
**Phase:** Phase 0 — Financial Foundations (No implementation code)

---

## 1. End-to-End Domain Relationship Map

```mermaid
flowchart LR
    TS["Term Sheet\n(Face, Coupon, Freq, Maturity, Call/Amort)"] --> VAL["Validation Layer"]
    CAL["Calendars & Conventions\n(DCF, Roll Rules, EOM, Ex-Div)"] --> SCH["Cash-Flow Schedule\n(Dates + Coupon + Principal)"]
    VAL --> SCH

    MD["Market Data Snapshot\n(Benchmark Par/Zero Yields, Spreads)"] --> YC["Yield Curve Engine\n(Bootstrapping & DF Interpolation)"]

    SCH --> PR["Pricing Engine"]
    YC --> PR
    PR --> OUT["Dirty Price, Accrued Interest,\nClean Price, YTM / YTW"]

    OUT --> ANA["Rate Risk Analytics\n(Duration, DV01, Convexity, KRD)"]
    OUT --> EL["Economic Demand & Elasticity\n(Demand Curve Q(P) / Bid Ladder Clearing)"]
    ANA -. "Links Yield Semi-Elasticity\nvia Chain Rule (dP/dy)" .-> EL
```

---

## 2. Core Financial Concepts & Relationships

### 2.1 Bond Fundamentals
A **bond** is a contractual debt instrument obligating an **issuer** to make scheduled cash payments to a **holder (investor)**:
- **Face Value (Par / Principal, $F$):** The nominal principal amount (typically `100` in quote convention or `1000` / `100,000` in settlement unit) repaid at maturity (or in installments for amortizing bonds).
- **Issue Date ($d_{\text{issue}}$) & Maturity Date ($d_{\text{mat}}$):** Contractual start and final redemption dates.
- **Settlement Date ($d_{\text{settle}}$):** The date cash and ownership actually exchange hands (e.g., `T+1` or `T+2` after trade date). **All discounting and accrued interest calculations anchor on Settlement Date, not Trade Date.**

### 2.2 Coupon Rate, Frequency & Term-Sheet Structures
- **Coupon Rate ($c$):** The annualized contractual interest rate applied to the **remaining outstanding principal**.
- **Coupon Frequency ($m$):** Number of coupon payments per year (`1` = annual, `2` = semi-annual, `4` = quarterly, `12` = monthly, `0` = zero-coupon).
- **Complex Structures in Production:**
  - *Zero-Coupon:* $c = 0$; issued at a discount, entire return comes from $F - P$.
  - *Step-Up / Step-Down:* $c(t)$ changes according to a schedule of step dates.
  - *Floating-Rate Note (FRN):* Coupon rate $= \text{Index}(t) + \text{Quoted Spread}$, optionally bounded by contractual floor and cap.
  - *Amortizing / Sinking Fund:* Outstanding principal $F_i$ steps down over time before maturity; subsequent coupons are paid only on the remaining unpaid principal.
  - *Callable / Putable:* Issuer (call) or holder (put) holds embedded early-redemption dates at contractual exercise prices.

### 2.3 Cash-Flow Schedule
The schedule translates term-sheet rules into exact `(accrual_start, accrual_end, payment_date, coupon_amount, principal_amount)` records:
- Dates are normally stepped **backward from maturity** so regular coupon anniversaries stay aligned (and **End-of-Month (EOM)** dates stay on month-end, e.g., Feb 28/29 $\leftrightarrow$ Aug 31).
- Unaligned issue/first-coupon or last-coupon/maturity spans produce **short or long stub periods**.
- Payment dates (when cash moves) shift via **business-day conventions** (`Following`, `Modified Following`, `Preceding`) against a holiday calendar. Crucially, some bonds shift accrual end dates too (*adjusted*), while others accrue to the unadjusted date and only shift the cash payment (*unadjusted*).

### 2.4 Day-Count Conventions (DCF)
A Day-Count Convention converts a date span $[d_1, d_2]$ into a fractional year $\text{DCF}(d_1, d_2)$. It serves **two distinct roles**:
1. **Accrual Fraction:** Calculating the exact accrued interest earned since the previous coupon date.
2. **Time-to-Cash-Flow ($t_i$):** Calculating the fractional years from settlement to each future cash flow for discounting.

Common conventions have subtle calendar edge cases:
- `30/360 US` vs. `30E/360`: differ on how day `31` and end-of-February (`28`/`29`) are clamped to `30`.
- `ACT/360` & `ACT/365F`: exact calendar day difference over fixed denominators (`360` or `365`).
- `ACT/ACT ISDA`: splits periods crossing leap-year boundaries into non-leap days `/365` + leap days `/366`.
- `ACT/ACT ICMA`: expresses fractions relative to the actual coupon period length ($\frac{\text{actual days}}{m \cdot \text{period days}}$), ensuring exact coupon accrual parity across uneven months.

### 2.5 Present Value, Clean Price, Dirty Price & Accrued Interest
- **Present Value (Dirty / Full Price, $P_{\text{dirty}}$):** The true economic value of all cash flows occurring strictly *after* settlement, discounted back to settlement date. This is the cash amount paid at settlement.
- **Accrued Interest ($AI$):** Between coupon dates, the seller earned interest from the previous coupon date $d_{\text{prev}}$ to $d_{\text{settle}}$. The buyer compensates the seller up front and collects the full upcoming coupon later:
  $$AI = F_{\text{outstanding}} \cdot c \cdot \text{DCF}(d_{\text{prev}}, d_{\text{settle}})$$
  *(In markets with an **ex-dividend / shut period**, settling inside the shut window means the seller keeps the next coupon, so $AI$ becomes **negative**: the buyer receives a price deduction for missing the upcoming coupon.)*
- **Clean (Quoted) Price ($P_{\text{clean}}$):**
  $$P_{\text{clean}} = P_{\text{dirty}} - AI$$
  **Why Clean vs. Dirty exists:** Market screens quote $P_{\text{clean}}$ so prices reflect interest-rate & credit changes smoothly rather than dropping abruptly by one full coupon on every coupon payment date.

### 2.6 Yield to Maturity (YTM) & Par/Premium/Discount Regimes
- **YTM ($y$):** The single constant annualized internal rate of return that equates the present value of future cash flows to the current dirty price.
- **Fundamental Inverse Relationship:** Because $y$ sits in the discount denominator, price and yield always move in opposite directions ($\frac{\partial P}{\partial y} < 0$) along a convex curve:
  - $c > y \implies P_{\text{clean}} > F$ (**Premium**)
  - $c = y \implies P_{\text{clean}} \approx F$ (**Par**, exact on coupon dates under matching frequency)
  - $c < y \implies P_{\text{clean}} < F$ (**Discount**)
- **Yield-to-Worst (YTW):** For callable bonds, the issuer may redeem early if yields fall; YTW is $\min(\text{YTM}, \text{YTC}_1, \dots, \text{YTC}_k)$ across valid call dates.

---

## 3. Critical Distinction: Rate Sensitivity vs. Price Elasticity of Demand

A frequent conceptual error is conflating **interest-rate sensitivity (Duration)** with **economic price elasticity of demand ($\varepsilon_d$)**. They measure completely different axes:

| Property | Interest-Rate Sensitivity (Modified Duration) | Economic Price Elasticity of Demand ($\varepsilon_d$) |
| :--- | :--- | :--- |
| **Question Answered** | *"If market interest rates rise by 1%, how much does the bond's **fair value** change?"* | *"If the offered **price** increases by 1%, how much does **investor demand quantity** change?"* |
| **Domain** | Financial valuation & discounting math (no investor behavior needed) | Microeconomics, primary book-building & order-book liquidity |
| **Independent Variable** | Market Yield / Interest Rate ($y$) | Offered Bond Price ($P$) (or equivalently offered yield/spread) |
| **Dependent Variable** | Bond Price ($P$) | Demanded Quantity / Order Volume ($Q$) |
| **Derivative** | $D_{\text{Mod}} = -\frac{1}{P}\frac{\partial P}{\partial y} > 0$ | $\varepsilon_d(P) = \frac{P}{Q}\frac{\partial Q}{\partial P} \le 0$ |

### Mathematically Defensible Approach for Bond Demand Elasticity
In real bond markets, institutional buyers make allocation decisions based on **yield / credit spread**, not raw dollar price alone—raising bond price lowers its yield, reducing investor demand. Therefore, a clean formulation connects both views:

1. **Parametric Demand Modeling (Explicitly Parameterized):**
   - **Constant-Elasticity Model:** $Q(P) = Q_0 \left(\frac{P}{P_0}\right)^{\varepsilon_d}$, yielding constant $\varepsilon_d < 0$.
   - **Yield-Anchored Logistic / Exponential Demand Model:** Define investor demand as an increasing function of offered yield $Q(y)$ (e.g., $Q(y) = \frac{Q_{\max}}{1 + e^{-\kappa (y - y_{50})}}$). Applying the chain rule links microeconomic demand directly to bond duration:
     $$\varepsilon_d(P) = \frac{P}{Q} \cdot \frac{dQ}{dy} \cdot \frac{dy}{dP} = -\frac{\eta_y(y)}{D_{\text{Mod}}(y)}$$
     where $\eta_y(y) = \frac{1}{Q}\frac{dQ}{dy} \ge 0$ is yield semi-elasticity and $D_{\text{Mod}} = -\frac{1}{P}\frac{dP}{dy}$.
     - **Insight:** Long-duration bonds exhibit *smaller* magnitude price elasticity per unit of yield-elasticity because a $1\%$ price move changes their yield by fewer basis points than a short-duration bond!
2. **Discrete Primary Book-Building / Bid-Ladder Clearing:**
   - Given a set of investor bids $\{(p_j, q_j)\}$ (or yield bids converted to clean/dirty prices via the pricing engine) and a target issue size $Q_{\text{target}}$, construct the cumulative demand curve $D(P) = \sum_{p_j \ge P} q_j$, solve the market-clearing cutoff price $P^*$ where $D(P^*) \ge Q_{\text{target}}$, and compute empirical **arc price elasticity** across adjacent price levels.

### Missing Business Assumptions (Explicitly Flagged)
Because the assignment does not provide historical order-book / book-building datasets, our model **must not invent calibrated empirical elasticity coefficients silently**:
- All demand curve parameters ($Q_0, \varepsilon_d, Q_{\max}, \kappa, y_{50}$) or bid-ladder orders **must be passed explicitly as inputs** (with documented illustrative sample scenarios in `data/`).
- Real-world elasticity also depends on missing business context: investor mix (mutual funds vs. insurers vs. retail), primary issuance vs. secondary dealer inventory, and cross-elasticity against competing benchmark bonds.
