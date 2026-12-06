"""Independent mathematical, statistical, and error-boundary tests for demand elasticity."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
import math

import numpy as np
import pytest

from bondforge.demand import (
    DemandDataset,
    DemandObservation,
    assess_demand_availability,
    compute_arc_elasticity,
    estimate_log_log_elasticity,
    validate_demand_model,
)
from bondforge.exceptions import ValidationError


def test_arc_elasticity_known_mathematical_examples_and_guards() -> None:
    # P1=100, Q1=120 -> P2=110, Q2=90
    # pct_Q = -30 / 105 = -2/7; pct_P = 10 / 105 = 2/21 => E = (-2/7) / (2/21) = -3.0
    o1 = DemandObservation(price=Decimal("100"), quantity=Decimal("120"))
    o2 = DemandObservation(price=Decimal("110"), quantity=Decimal("90"))
    res = compute_arc_elasticity(o1, o2, bond_id="ARC-EX")
    assert res.arc_elasticity == Decimal("-3")
    assert res.interpretation == "elastic"

    # Zero demand change => perfectly inelastic (0)
    o3 = DemandObservation(price=Decimal("105"), quantity=Decimal("120"))
    res_inelastic = compute_arc_elasticity(o1, o3)
    assert res_inelastic.arc_elasticity == Decimal("0")
    assert res_inelastic.interpretation == "perfectly_inelastic"

    # Zero-denominator & unit mismatch guards
    with pytest.raises(ValidationError):
        compute_arc_elasticity(o1, DemandObservation(price=Decimal("100"), quantity=Decimal("80")))
    with pytest.raises(ValidationError):
        compute_arc_elasticity(
            DemandObservation(price=Decimal("100"), quantity=Decimal("0")),
            DemandObservation(price=Decimal("105"), quantity=Decimal("0")),
        )
    with pytest.raises(ValidationError):
        compute_arc_elasticity(
            o1,
            DemandObservation(price=Decimal("105"), quantity=Decimal("100"), unit_quantity="lots"),
        )


def test_synthetic_log_log_regression_recovers_known_coefficient_and_ci() -> None:
    # Labelled synthetic log-log dataset: ln(Q) = ln(1000) - 2.5 * ln(P/100) + eps
    # True alpha = ln(1000) + 2.5 * ln(100), true beta = -2.5
    rng = np.random.default_rng(42)
    prices = np.linspace(92.0, 108.0, 20)
    true_beta = -2.5
    true_alpha = math.log(1000.0) - true_beta * math.log(100.0)
    noise = rng.normal(0.0, 0.015, size=len(prices))
    quantities = np.exp(true_alpha + true_beta * np.log(prices) + noise)

    observations = tuple(
        DemandObservation(
            price=Decimal(f"{p:.6f}"),
            quantity=Decimal(f"{q:.6f}"),
            observed_at=date(2026, 1, 1 + i),
        )
        for i, (p, q) in enumerate(zip(prices, quantities))
    )
    dataset = DemandDataset(
        dataset_id="SYNTH-DEMAND-1",
        bond_id="SYNTH-BOND",
        source="SYNTHETIC_UNIT_TEST",
        observation_period="2026-01-01 to 2026-01-20",
        is_synthetic=True,
        observations=observations,
    )

    fit = estimate_log_log_elasticity(dataset, min_observations=5, confidence_level=0.95)
    assert fit.is_synthetic is True
    assert fit.n_observations == 20
    assert abs(fit.elasticity_beta - true_beta) < 0.15
    assert fit.confidence_interval[0] < fit.elasticity_beta < fit.confidence_interval[1]
    assert fit.confidence_interval[0] < true_beta < fit.confidence_interval[1]
    assert fit.diagnostics.r_squared > 0.98
    assert abs(fit.diagnostics.mean_residual) < 1e-12
    assert "not automatically a causal" in fit.causal_disclaimer

    # Out-of-sample holdout validation
    val = validate_demand_model(dataset, train_fraction=0.75, min_train_observations=5, min_test_observations=3)
    assert val.train_size == 15
    assert val.test_size == 5
    assert val.out_of_sample_rmse_log_q < 0.05
    assert val.out_of_sample_mape_q < 0.05


def test_insufficient_zero_demand_degenerate_and_unavailable_cases() -> None:
    status_none = assess_demand_availability(None)
    assert status_none.elasticity_available is False

    # Too few observations (< 5)
    small_ds = DemandDataset(
        dataset_id="SMALL",
        bond_id="B1",
        source="SYNTHETIC_UNIT_TEST",
        observation_period="2026-01",
        is_synthetic=True,
        observations=(
            DemandObservation(price=Decimal("98"), quantity=Decimal("100")),
            DemandObservation(price=Decimal("100"), quantity=Decimal("95")),
            DemandObservation(price=Decimal("102"), quantity=Decimal("90")),
        ),
    )
    assert assess_demand_availability(small_ds, min_observations=5).elasticity_available is False
    with pytest.raises(ValidationError):
        estimate_log_log_elasticity(small_ds, min_observations=5)

    # Zero quantity invalid for ln(Q)
    zero_q_ds = DemandDataset(
        dataset_id="ZERO-Q",
        bond_id="B1",
        source="SYNTHETIC_UNIT_TEST",
        observation_period="2026-01",
        is_synthetic=True,
        observations=tuple(
            DemandObservation(price=Decimal(str(95 + i)), quantity=Decimal("0" if i == 0 else "50"))
            for i in range(6)
        ),
    )
    with pytest.raises(ValidationError):
        estimate_log_log_elasticity(zero_q_ds, min_observations=5)

    # Degenerate zero-variance price input
    flat_p_ds = DemandDataset(
        dataset_id="FLAT-P",
        bond_id="B1",
        source="SYNTHETIC_UNIT_TEST",
        observation_period="2026-01",
        is_synthetic=True,
        observations=tuple(
            DemandObservation(price=Decimal("100"), quantity=Decimal(str(50 + i)))
            for i in range(6)
        ),
    )
    with pytest.raises(ValidationError):
        estimate_log_log_elasticity(flat_p_ds, min_observations=5)
