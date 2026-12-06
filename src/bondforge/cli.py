"""Deterministic sample evaluation smoke runner for BONDForge."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from bondforge.analytics import analyze_yields, compute_convexity, compute_duration, compute_dv01_pv01
from bondforge.batch import BatchExecutionMode, BatchPriceItem, price_batch
from bondforge.config import AppSettings
from bondforge.demand import DemandDataset, compute_arc_elasticity, estimate_log_log_elasticity
from bondforge.market_data import load_market_snapshot_json
from bondforge.models import BondTermSheet, CompoundingConvention, DayCountConvention, PriceQuoteType
from bondforge.pricing import price_from_curve, price_from_yield
from bondforge.schedules import generate_schedule
from bondforge.yield_curve import (
    CurveConstructionConfig,
    ExtrapolationPolicy,
    InterpolationMethod,
    build_curve_from_snapshot,
)


def run_smoke_evaluation(data_dir: Path | None = None) -> dict[str, Any]:
    """Execute deterministic end-to-end sample evaluation across supplied data fixtures."""
    settings = AppSettings.from_env()
    resolved_data = data_dir or settings.data_dir

    bonds_raw = json.loads((resolved_data / "sample_bonds.json").read_text(encoding="utf-8"))
    snapshot = load_market_snapshot_json(resolved_data / "sample_market_snapshot.json")

    curve_cfg = CurveConstructionConfig(
        curve_id=f"SMOKE-{snapshot.snapshot_id}",
        currency=snapshot.currency,
        valuation_date=snapshot.valuation_date,
        day_count=DayCountConvention.ACT_365F,
        compounding=CompoundingConvention.CONTINUOUS,
        interpolation=InterpolationMethod.LOG_LINEAR_DF,
        extrapolation=ExtrapolationPolicy.FLAT_FORWARD,
    )
    curve = build_curve_from_snapshot(snapshot, curve_cfg)

    bond_reports: list[dict[str, Any]] = []
    batch_items: list[BatchPriceItem] = []

    for entry in bonds_raw:
        ts = BondTermSheet.model_validate(entry["term_sheet"])
        settle = date.fromisoformat(entry["settlement_date"])
        ytm = Decimal(entry["default_ytm"])

        sched = generate_schedule(ts)
        ytm_priced = price_from_yield(ts, settle, ytm)
        curve_priced = price_from_curve(ts, settle, curve)
        dur = compute_duration(ts, settle, ytm)
        conv = compute_convexity(ts, settle, ytm)
        risk = compute_dv01_pv01(ts, settle, ytm)

        yield_summary: dict[str, Any] = {"ytm": str(ytm)}
        if not ts.amortization_schedule:
            y_res = analyze_yields(
                ts, settle, ytm_priced.clean_price, quote_type=PriceQuoteType.CLEAN
            )
            yield_summary = {
                "ytm": str(y_res.ytm),
                "ytc": str(y_res.ytc) if y_res.ytc is not None else None,
                "ytw": str(y_res.ytw) if y_res.ytw is not None else None,
                "worst_event_type": y_res.worst_event_type,
            }

        bond_reports.append(
            {
                "bond_id": ts.bond_id,
                "label": entry.get("label", ts.bond_id),
                "schedule_periods": len(sched.cashflows),
                "total_principal": str(sum((cf.principal_amount for cf in sched.cashflows), Decimal("0"))),
                "ytm_pricing": {
                    "clean_price": str(round(ytm_priced.clean_price, 6)),
                    "dirty_price": str(round(ytm_priced.dirty_price, 6)),
                    "accrued_interest": str(round(ytm_priced.accrued_interest, 6)),
                },
                "curve_pricing": {
                    "clean_price": str(round(curve_priced.clean_price, 6)),
                    "dirty_price": str(round(curve_priced.dirty_price, 6)),
                },
                "yield_analytics": yield_summary,
                "risk": {
                    "macaulay_duration": str(round(dur.macaulay_duration, 6)),
                    "modified_duration": str(round(dur.modified_duration, 6)),
                    "convexity": str(round(conv.convexity, 6)),
                    "dv01": str(round(risk.dv01_analytic, 8)),
                },
            }
        )
        batch_items.append(
            BatchPriceItem(term_sheet=ts, settlement_date=settle, pricing_method="YTM", ytm=ytm)
        )
        batch_items.append(
            BatchPriceItem(term_sheet=ts, settlement_date=settle, pricing_method="CURVE", curve=curve)
        )

    batch_summary = price_batch(batch_items, execution_mode=BatchExecutionMode.SEQUENTIAL)

    demand_summary: dict[str, Any] = {"available": False}
    demand_path = resolved_data / "sample_demand_synthetic.json"
    if demand_path.is_file():
        ds = DemandDataset.model_validate_json(demand_path.read_text(encoding="utf-8"))
        fit = estimate_log_log_elasticity(ds)
        arc = compute_arc_elasticity(ds.observations[4], ds.observations[8], bond_id=ds.bond_id)
        demand_summary = {
            "available": True,
            "is_synthetic_demo_only": ds.is_synthetic,
            "source": ds.source,
            "arc_elasticity_100_to_105": str(round(arc.arc_elasticity, 6)),
            "log_log_beta": round(fit.elasticity_beta, 6),
            "r_squared": round(fit.diagnostics.r_squared, 6),
        }

    return {
        "market_snapshot": {
            "snapshot_id": snapshot.snapshot_id,
            "quote_count": len(snapshot.quotes),
            "content_hash": snapshot.content_hash,
            "curve_nodes": len(curve.nodes),
        },
        "bonds": bond_reports,
        "batch_summary": {
            "total_items": batch_summary.total_items,
            "succeeded": batch_summary.succeeded,
            "failed": batch_summary.failed,
            "elapsed_ms": round(batch_summary.elapsed_ms, 3),
        },
        "synthetic_demand_demo": demand_summary,
    }


def main() -> None:
    report = run_smoke_evaluation()
    print("=== BONDForge Deterministic Startup Evaluation ===")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
