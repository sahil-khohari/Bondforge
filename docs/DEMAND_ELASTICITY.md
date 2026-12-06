# BONDForge — Economic Price Elasticity of Demand

**Module:** `src/bondforge/demand.py`  
**Phase:** Phase 4 — Part I

---

## 1. Fundamental Conceptual Separation

- **Modified Duration / DV01** measures how a bond's *fair valuation price* reacts to *interest-rate changes* ($\frac{\partial P}{\partial y}$).
- **Price Elasticity of Demand** measures how *investor quantity demanded* responds to *offered price changes* ($\frac{\partial Q / Q}{\partial P / P}$).

`demand.py` is completely decoupled from `pricing.py` and `analytics.py`. It **never** infers demand elasticity from duration, convexity, or yields, and explicitly reports elasticity as unavailable (`assess_demand_availability`) if empirical demand observations are absent or insufficient.

---

## 2. Implemented Methods

### Method 1: Midpoint Arc Elasticity (`compute_arc_elasticity`)
$$E = \frac{(Q_2 - Q_1) / \frac{Q_1 + Q_2}{2}}{(P_2 - P_1) / \frac{P_1 + P_2}{2}}$$
- Validates $P_1, P_2 > 0$, $Q_1, Q_2 \ge 0$, identical `unit_price` and `unit_quantity`, and rejects zero denominators ($P_1 = P_2$ or $Q_1 + Q_2 = 0$).

### Method 2: Log-Log OLS Regression (`estimate_log_log_elasticity`)
$$\ln(Q) = \alpha + \beta \ln(P) + \varepsilon$$
- Estimated using `scipy.stats.linregress` with Student-$t$ confidence intervals (`scipy.stats.t.ppf`, $df = n - 2$).
- Enforces strictly positive prices and quantities (`Q > 0`), configurable `min_observations` ($\ge 3$), and positive price variance ($\text{Var}(\ln P) > 10^{-18}$).
- Outputs `alpha`, `elasticity_beta`, `standard_error`, `confidence_interval`, `r_squared`, `adjusted_r_squared`, `residual_std_error`, `t_statistic`, `p_value`, `residuals`, and provenance (`source`, `observation_period`, `is_synthetic`).

### Method 3: Holdout Model Validation (`validate_demand_model`)
- Splits observations into training and holdout test subsets, computing out-of-sample `RMSE(ln Q)`, `MAPE(Q)`, and prediction residuals.

---

## 3. Limitations of Regression-Based Inference

1. **Association $\ne$ Causation:** OLS log-log $\hat{\beta}$ captures statistical co-movement in observed quotes/volumes. Without instrumental variables or exogenous supply shocks, simultaneity bias (prices and quantities clearing jointly) can confound structural demand curves.
2. **Constant-Elasticity Assumption:** Log-log regression assumes constant $\beta$ across the observed price range; extreme price regimes may violate log-linearity.
3. **Positive Quantity Requirement:** Zero-demand observations cannot enter $\ln(Q)$ and must be handled outside log-linear OLS (e.g., via discrete order-book / Tobit modeling, not claimed here).
