"""Empirical economic price elasticity of demand module (completely independent of duration/convexity)."""

from __future__ import annotations

import math
from datetime import date, datetime
from decimal import Decimal, localcontext

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, field_validator
from scipy import stats

from bondforge.conventions import DECIMAL_PRECISION
from bondforge.exceptions import ValidationError


class DemandObservation(BaseModel):
    """Single observed (price, demanded_quantity) point with explicit unit conventions."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    price: Decimal = Field(gt=Decimal("0"))
    quantity: Decimal = Field(ge=Decimal("0"))
    observed_at: date | datetime | None = None
    unit_price: str = Field(default="per_100_face_value", min_length=1, max_length=64)
    unit_quantity: str = Field(default="face_value_units", min_length=1, max_length=64)

    @field_validator("price", "quantity")
    @classmethod
    def _validate_finite(cls, value: Decimal) -> Decimal:
        if not value.is_finite():
            raise ValueError(f"Demand observation value must be finite, got {value}")
        return value


class DemandDataset(BaseModel):
    """Explicit empirical or labelled-synthetic demand dataset for log-log elasticity estimation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    dataset_id: str = Field(min_length=1, max_length=128)
    bond_id: str = Field(min_length=1, max_length=128)
    source: str = Field(min_length=1, max_length=128)
    observation_period: str = Field(min_length=1, max_length=128)
    is_synthetic: bool = False
    observations: tuple[DemandObservation, ...]


class ArcElasticityResult(BaseModel):
    """Midpoint arc price elasticity between two observed price-quantity points."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    bond_id: str
    p1: Decimal
    q1: Decimal
    p2: Decimal
    q2: Decimal
    price_unit: str
    quantity_unit: str
    pct_quantity_change: Decimal
    pct_price_change: Decimal
    arc_elasticity: Decimal
    interpretation: str


class RegressionDiagnostics(BaseModel):
    """Statistical fit and residual diagnostics for log-log OLS demand estimation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    r_squared: float
    adjusted_r_squared: float
    residual_std_error: float
    t_statistic: float | None
    p_value: float
    mean_residual: float
    max_abs_residual: float
    residuals: tuple[float, ...]


class LogLogElasticityResult(BaseModel):
    """Empirical log-log demand regression output: ln(Q) = alpha + beta * ln(P) + eps."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    dataset_id: str
    bond_id: str
    source: str
    observation_period: str
    is_synthetic: bool
    price_unit: str
    quantity_unit: str
    n_observations: int
    alpha: float
    elasticity_beta: float
    standard_error: float
    confidence_level: float
    confidence_interval: tuple[float, float]
    diagnostics: RegressionDiagnostics
    causal_disclaimer: str


class DemandValidationResult(BaseModel):
    """Out-of-sample holdout validation diagnostics for log-log demand elasticity."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    dataset_id: str
    bond_id: str
    train_size: int
    test_size: int
    estimated_elasticity: float
    in_sample_r_squared: float
    out_of_sample_rmse_log_q: float
    out_of_sample_mape_q: float
    out_of_sample_residuals: tuple[float, ...]
    predicted_quantities: tuple[float, ...]
    actual_quantities: tuple[float, ...]


class DemandAvailabilityStatus(BaseModel):
    """Explicit availability report when demand observations are missing or insufficient."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    bond_id: str
    elasticity_available: bool
    reason: str


def assess_demand_availability(
    dataset: DemandDataset | None,
    *,
    min_observations: int = 5,
) -> DemandAvailabilityStatus:
    """Explicitly report whether demand observations are sufficient (never infer from duration)."""
    if dataset is None or not dataset.observations:
        return DemandAvailabilityStatus(
            bond_id=dataset.bond_id if dataset else "UNKNOWN",
            elasticity_available=False,
            reason="Demand elasticity unavailable: no empirical demand observations supplied",
        )
    positive_q = [obs for obs in dataset.observations if obs.quantity > Decimal("0")]
    if len(positive_q) < min_observations:
        return DemandAvailabilityStatus(
            bond_id=dataset.bond_id,
            elasticity_available=False,
            reason=(
                f"Demand elasticity unavailable: {len(positive_q)} positive-quantity observations "
                f"found, fewer than required minimum {min_observations}"
            ),
        )
    return DemandAvailabilityStatus(
        bond_id=dataset.bond_id,
        elasticity_available=True,
        reason=f"Available ({len(positive_q)} positive observations)",
    )


def compute_arc_elasticity(
    obs1: DemandObservation,
    obs2: DemandObservation,
    *,
    bond_id: str = "UNSPECIFIED",
) -> ArcElasticityResult:
    """Compute midpoint arc price elasticity between two observed (price, quantity) points."""
    if obs1.unit_price != obs2.unit_price or obs1.unit_quantity != obs2.unit_quantity:
        raise ValidationError(
            "Arc elasticity requires identical price and quantity units on both observations"
        )
    if obs1.price <= Decimal("0") or obs2.price <= Decimal("0"):
        raise ValidationError("Observed prices must be strictly positive")
    if obs1.quantity < Decimal("0") or obs2.quantity < Decimal("0"):
        raise ValidationError("Observed quantities must be non-negative")
    if obs1.price == obs2.price:
        raise ValidationError("Arc elasticity undefined when P1 == P2 (zero price denominator)")
    if obs1.quantity + obs2.quantity == Decimal("0"):
        raise ValidationError("Arc elasticity undefined when Q1 == Q2 == 0 (zero quantity midpoint)")

    with localcontext() as ctx:
        ctx.prec = DECIMAL_PRECISION
        q_mid = (obs1.quantity + obs2.quantity) / Decimal("2")
        p_mid = (obs1.price + obs2.price) / Decimal("2")
        pct_q = (obs2.quantity - obs1.quantity) / q_mid
        pct_p = (obs2.price - obs1.price) / p_mid
        elasticity = pct_q / pct_p

    abs_e = abs(elasticity)
    if elasticity == Decimal("0"):
        interp = "perfectly_inelastic"
    elif abs_e < Decimal("1"):
        interp = "inelastic"
    elif abs_e == Decimal("1"):
        interp = "unit_elastic"
    else:
        interp = "elastic"

    return ArcElasticityResult(
        bond_id=bond_id,
        p1=obs1.price,
        q1=obs1.quantity,
        p2=obs2.price,
        q2=obs2.quantity,
        price_unit=obs1.unit_price,
        quantity_unit=obs1.unit_quantity,
        pct_quantity_change=pct_q,
        pct_price_change=pct_p,
        arc_elasticity=elasticity,
        interpretation=interp,
    )


def _validate_dataset_units(dataset: DemandDataset) -> tuple[str, str]:
    if not dataset.observations:
        raise ValidationError("DemandDataset contains no observations")
    u_p = dataset.observations[0].unit_price
    u_q = dataset.observations[0].unit_quantity
    for obs in dataset.observations[1:]:
        if obs.unit_price != u_p or obs.unit_quantity != u_q:
            raise ValidationError("All observations in DemandDataset must share consistent price/quantity units")
    return u_p, u_q


def estimate_log_log_elasticity(
    dataset: DemandDataset | None,
    *,
    min_observations: int = 5,
    confidence_level: float = 0.95,
) -> LogLogElasticityResult:
    """Estimate empirical price elasticity via OLS regression: ln(Q) = alpha + beta * ln(P) + eps."""
    if dataset is None:
        raise ValidationError("Demand elasticity unavailable: no DemandDataset supplied")
    if min_observations < 3:
        raise ValidationError("min_observations must be >= 3 to compute regression degrees of freedom")
    if not (0.0 < confidence_level < 1.0):
        raise ValidationError(f"confidence_level must lie in (0, 1), got {confidence_level}")

    u_p, u_q = _validate_dataset_units(dataset)
    n = len(dataset.observations)
    if n < min_observations:
        raise ValidationError(
            f"Insufficient observations ({n}) for log-log elasticity estimation; minimum required is {min_observations}"
        )

    prices = np.array([float(o.price) for o in dataset.observations], dtype=np.float64)
    quantities = np.array([float(o.quantity) for o in dataset.observations], dtype=np.float64)

    if np.any(~np.isfinite(prices)) or np.any(~np.isfinite(quantities)):
        raise ValidationError("Non-finite values in DemandDataset")
    if np.any(prices <= 0.0):
        raise ValidationError("All prices must be strictly positive for log-log estimation")
    if np.any(quantities <= 0.0):
        raise ValidationError("All quantities must be strictly positive for ln(Q) log-log estimation")

    ln_p = np.log(prices)
    ln_q = np.log(quantities)

    if float(np.var(ln_p)) <= 1e-18:
        raise ValidationError(
            "Degenerate regression input: all observed prices are identical (zero variance in ln(P))"
        )

    reg = stats.linregress(ln_p, ln_q)
    alpha = float(reg.intercept)
    beta = float(reg.slope)
    stderr = float(reg.stderr)
    r_val = float(reg.rvalue)
    r_sq = r_val * r_val
    adj_r_sq = 1.0 - (1.0 - r_sq) * (n - 1) / (n - 2)

    fitted_ln_q = alpha + beta * ln_p
    residuals = ln_q - fitted_ln_q
    rss = float(np.sum(residuals ** 2))
    rse = math.sqrt(rss / (n - 2))

    df = n - 2
    t_crit = float(stats.t.ppf(0.5 + confidence_level / 2.0, df=df))
    ci_low = beta - t_crit * stderr
    ci_high = beta + t_crit * stderr

    if stderr <= 1e-15:
        t_stat: float | None = None
        p_val = 0.0
    else:
        t_stat = beta / stderr
        p_val = float(reg.pvalue)

    return LogLogElasticityResult(
        dataset_id=dataset.dataset_id,
        bond_id=dataset.bond_id,
        source=dataset.source,
        observation_period=dataset.observation_period,
        is_synthetic=dataset.is_synthetic,
        price_unit=u_p,
        quantity_unit=u_q,
        n_observations=n,
        alpha=alpha,
        elasticity_beta=beta,
        standard_error=stderr,
        confidence_level=confidence_level,
        confidence_interval=(ci_low, ci_high),
        diagnostics=RegressionDiagnostics(
            r_squared=r_sq,
            adjusted_r_squared=adj_r_sq,
            residual_std_error=rse,
            t_statistic=t_stat,
            p_value=p_val,
            mean_residual=float(np.mean(residuals)),
            max_abs_residual=float(np.max(np.abs(residuals))),
            residuals=tuple(float(r) for r in residuals),
        ),
        causal_disclaimer=(
            "Estimated beta reflects empirical log-log statistical association in observed data "
            "and is not automatically a causal structural demand response without endogeneity controls."
        ),
    )


def validate_demand_model(
    dataset: DemandDataset,
    *,
    train_fraction: float = 0.8,
    min_train_observations: int = 5,
    min_test_observations: int = 2,
    confidence_level: float = 0.95,
) -> DemandValidationResult:
    """Perform out-of-sample holdout validation and residual diagnostics on a DemandDataset."""
    if not (0.1 <= train_fraction <= 0.95):
        raise ValidationError(f"train_fraction must lie in [0.1, 0.95], got {train_fraction}")

    n = len(dataset.observations)
    split_idx = int(round(n * train_fraction))
    if split_idx < min_train_observations or (n - split_idx) < min_test_observations:
        raise ValidationError(
            f"Dataset size {n} insufficient for train>={min_train_observations} and test>={min_test_observations}"
        )

    train_ds = DemandDataset(
        dataset_id=f"{dataset.dataset_id}__train",
        bond_id=dataset.bond_id,
        source=dataset.source,
        observation_period=dataset.observation_period,
        is_synthetic=dataset.is_synthetic,
        observations=dataset.observations[:split_idx],
    )
    fit = estimate_log_log_elasticity(
        train_ds,
        min_observations=min_train_observations,
        confidence_level=confidence_level,
    )

    test_obs = dataset.observations[split_idx:]
    test_p = np.array([float(o.price) for o in test_obs], dtype=np.float64)
    test_q = np.array([float(o.quantity) for o in test_obs], dtype=np.float64)
    if np.any(test_p <= 0.0) or np.any(test_q <= 0.0):
        raise ValidationError("Out-of-sample test prices and quantities must be strictly positive")

    pred_ln_q = fit.alpha + fit.elasticity_beta * np.log(test_p)
    actual_ln_q = np.log(test_q)
    ln_residuals = actual_ln_q - pred_ln_q
    pred_q = np.exp(pred_ln_q)

    rmse_ln = float(np.sqrt(np.mean(ln_residuals ** 2)))
    mape_q = float(np.mean(np.abs(test_q - pred_q) / test_q))

    return DemandValidationResult(
        dataset_id=dataset.dataset_id,
        bond_id=dataset.bond_id,
        train_size=len(train_ds.observations),
        test_size=len(test_obs),
        estimated_elasticity=fit.elasticity_beta,
        in_sample_r_squared=fit.diagnostics.r_squared,
        out_of_sample_rmse_log_q=rmse_ln,
        out_of_sample_mape_q=mape_q,
        out_of_sample_residuals=tuple(float(r) for r in ln_residuals),
        predicted_quantities=tuple(float(q) for q in pred_q),
        actual_quantities=tuple(float(q) for q in test_q),
    )
