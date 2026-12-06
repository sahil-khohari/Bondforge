"""Service orchestration and audit trail for the BONDForge FastAPI layer (no domain math duplication)."""

from __future__ import annotations

import json
import threading
import uuid
from collections import deque
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from bondforge.analytics import (
    analyze_yield_sensitivity,
    analyze_yields,
    compute_convexity,
    compute_curve_effective_risk,
    compute_duration,
    compute_dv01_pv01,
)
from bondforge.api_models import (
    AuditRecord,
    AuditSummaryResponse,
    BatchBondItemResponse,
    BatchBondPriceRequest,
    BatchBondPriceResponse,
    BondAnalyticsRequest,
    BondAnalyticsResponse,
    BondPriceRequest,
    BondPriceResponse,
    CalendarConfigInput,
    CashFlowsRequest,
    CashFlowsResponse,
    CurveInput,
    CurvePriceRequest,
    CurveValidateRequest,
    CurveValidateResponse,
    DemandElasticityRequest,
    DemandElasticityResponse,
    ForwardSegment,
    HealthResponse,
    MarketSnapshotResponse,
    MarketSnapshotValidateRequest,
    YieldAnalyticsRequest,
    YieldAnalyticsResponse,
)
from bondforge.batch import (
    BatchFailurePolicy,
    BatchItemOutcome,
    BatchPriceItem,
    price_batch,
)
from bondforge.calendars import HolidayCalendar, build_calendar
from bondforge.config import AppSettings
from bondforge.demand import (
    assess_demand_availability,
    compute_arc_elasticity,
    estimate_log_log_elasticity,
    validate_demand_model,
)
from bondforge.exceptions import BondForgeError, CurveArbitrageError, ValidationError
from bondforge.market_data import validate_snapshot_freshness
from bondforge.pricing import price_from_curve, price_from_yield
from bondforge.schedules import generate_schedule
from bondforge.yield_curve import (
    ForwardCompounding,
    YieldCurve,
    build_curve_from_discount_factors,
    build_curve_from_snapshot,
    build_curve_from_zero_rates,
)


class AuditStore:
    """Thread-safe bounded in-memory audit log with optional JSONL persistence."""

    def __init__(self, max_records: int = 500, log_path: Path | None = None) -> None:
        self._lock = threading.Lock()
        self._records: deque[AuditRecord] = deque(maxlen=max_records)
        self._total_count = 0
        self._log_path = log_path

    def record(
        self,
        *,
        instrument_id: str,
        pricing_method: str,
        snapshot_reference: str | None = None,
        metadata: dict[str, str] | None = None,
    ) -> AuditRecord:
        entry = AuditRecord(
            calculation_id=uuid.uuid4().hex[:16],
            instrument_id=instrument_id,
            timestamp=datetime.now(timezone.utc),
            pricing_method=pricing_method,
            snapshot_reference=snapshot_reference,
            metadata=metadata or {},
        )
        with self._lock:
            self._records.appendleft(entry)
            self._total_count += 1
            if self._log_path is not None:
                self._log_path.parent.mkdir(parents=True, exist_ok=True)
                with self._log_path.open("a", encoding="utf-8") as fh:
                    fh.write(entry.model_dump_json() + "\n")
        return entry

    def summary(self, limit: int = 25) -> AuditSummaryResponse:
        with self._lock:
            return AuditSummaryResponse(
                total_calculations=self._total_count,
                recent_records=tuple(list(self._records)[:limit]),
            )


def _resolve_request_calendar(cal_cfg: CalendarConfigInput | None) -> HolidayCalendar | None:
    if cal_cfg is None:
        return None
    return build_calendar(
        cal_cfg.calendar_id,
        holidays=cal_cfg.holidays,
        weekend_days=cal_cfg.weekend_days,
    )


def _build_curve_from_input(curve_input: CurveInput, settings: AppSettings) -> tuple[YieldCurve, str | None]:
    has_zero = len(curve_input.zero_nodes) > 0
    has_df = len(curve_input.df_nodes) > 0
    has_snap = curve_input.snapshot is not None
    provided = int(has_zero) + int(has_df) + int(has_snap)
    if provided != 1:
        raise ValidationError(
            "CurveInput must supply exactly one of: zero_nodes, df_nodes, or snapshot"
        )

    if has_zero:
        if len(curve_input.zero_nodes) > settings.max_curve_nodes:
            raise ValidationError(f"Curve nodes exceed max limit {settings.max_curve_nodes}")
        nodes = [
            (n.maturity_date, n.value, n.source_instrument_id)
            for n in curve_input.zero_nodes
        ]
        return build_curve_from_zero_rates(nodes, curve_input.config), None

    if has_df:
        if len(curve_input.df_nodes) > settings.max_curve_nodes:
            raise ValidationError(f"Curve nodes exceed max limit {settings.max_curve_nodes}")
        nodes = [
            (n.maturity_date, n.value, n.source_instrument_id)
            for n in curve_input.df_nodes
        ]
        return build_curve_from_discount_factors(nodes, curve_input.config), None

    assert curve_input.snapshot is not None
    if len(curve_input.snapshot.quotes) > settings.max_curve_nodes:
        raise ValidationError(f"Snapshot quotes exceed max limit {settings.max_curve_nodes}")
    return (
        build_curve_from_snapshot(curve_input.snapshot, curve_input.config),
        curve_input.snapshot.snapshot_id,
    )


class BondForgeService:
    """Stateless API orchestration delegating all calculations to the BondForge domain engine."""

    def __init__(self, settings: AppSettings) -> None:
        self.settings = settings
        self.audit = AuditStore(
            max_records=settings.max_audit_records,
            log_path=settings.audit_log_path,
        )

    def health(self) -> HealthResponse:
        return HealthResponse(
            status="ok",
            version=self.settings.app_version,
            engine_available=True,
            modules=(
                "pricing",
                "conventions",
                "calendars",
                "schedules",
                "market_data",
                "yield_curve",
                "analytics",
                "demand",
            ),
        )

    def price_bond(self, req: BondPriceRequest) -> BondPriceResponse:
        cal = _resolve_request_calendar(req.calendar_config)
        snap_ref: str | None = None

        if req.pricing_method == "YTM":
            if req.ytm is None:
                raise ValidationError("pricing_method='YTM' requires explicit 'ytm' input")
            priced = price_from_yield(
                req.term_sheet,
                req.settlement_date,
                req.ytm,
                compounding=req.compounding,
                compounding_frequency=req.compounding_frequency,
                use_street_convention=req.use_street_convention,
                calendar=cal,
                fixings=req.fixings,
                quantize_output=req.quantize_output,
            )
        else:
            if req.curve is None:
                raise ValidationError("pricing_method='CURVE' requires explicit 'curve' input")
            curve, snap_ref = _build_curve_from_input(req.curve, self.settings)
            priced = price_from_curve(
                req.term_sheet,
                req.settlement_date,
                curve,
                credit_spread=req.credit_spread,
                calendar=cal,
                fixings=req.fixings,
                quantize_output=req.quantize_output,
            )
            snap_ref = snap_ref or curve.metadata.curve_id

        audit_rec = self.audit.record(
            instrument_id=req.term_sheet.bond_id,
            pricing_method=f"PRICE_{req.pricing_method}",
            snapshot_reference=snap_ref,
            metadata={
                "settlement_date": req.settlement_date.isoformat(),
                "currency": req.term_sheet.currency,
                "day_count": req.term_sheet.day_count.value,
            },
        )
        return BondPriceResponse(
            calculation_id=audit_rec.calculation_id,
            timestamp=audit_rec.timestamp,
            bond_id=priced.bond_id,
            currency=req.term_sheet.currency,
            settlement_date=priced.settlement_date,
            pricing_method=req.pricing_method,
            dirty_price=priced.dirty_price,
            clean_price=priced.clean_price,
            accrued_interest=priced.accrued_interest,
            ytm=priced.ytm,
            compounding=priced.compounding,
            day_count=priced.day_count,
            precision_mode=priced.precision_mode,
            remaining_cashflows=priced.remaining_cashflows,
            is_ex_dividend=priced.is_ex_dividend,
            provenance=priced.provenance,
            audit_record=audit_rec,
        )

    def analyze_yields(self, req: YieldAnalyticsRequest) -> YieldAnalyticsResponse:
        cal = _resolve_request_calendar(req.calendar_config)
        res = analyze_yields(
            req.term_sheet,
            req.settlement_date,
            req.target_price,
            quote_type=req.quote_type,
            compounding=req.compounding,
            compounding_frequency=req.compounding_frequency,
            use_street_convention=req.use_street_convention,
            calendar=cal,
            fixings=req.fixings,
        )
        audit_rec = self.audit.record(
            instrument_id=req.term_sheet.bond_id,
            pricing_method="YIELD_ANALYTICS",
            metadata={
                "quote_type": req.quote_type.value,
                "worst_event_type": res.worst_event_type,
            },
        )
        return YieldAnalyticsResponse(
            calculation_id=audit_rec.calculation_id,
            timestamp=audit_rec.timestamp,
            result=res,
            audit_record=audit_rec,
        )

    def analyze_risk(self, req: BondAnalyticsRequest) -> BondAnalyticsResponse:
        if len(req.shock_bps_list) > self.settings.max_shock_scenarios:
            raise ValidationError(
                f"shock_bps_list exceeds max limit {self.settings.max_shock_scenarios}"
            )
        cal = _resolve_request_calendar(req.calendar_config)
        snap_ref: str | None = None

        if req.pricing_method == "YTM":
            if req.ytm is None:
                raise ValidationError("pricing_method='YTM' requires explicit 'ytm' input")
            dur = compute_duration(
                req.term_sheet,
                req.settlement_date,
                req.ytm,
                compounding=req.compounding,
                compounding_frequency=req.compounding_frequency,
                use_street_convention=req.use_street_convention,
                calendar=cal,
                fixings=req.fixings,
            )
            conv = compute_convexity(
                req.term_sheet,
                req.settlement_date,
                req.ytm,
                compounding=req.compounding,
                compounding_frequency=req.compounding_frequency,
                use_street_convention=req.use_street_convention,
                calendar=cal,
                fixings=req.fixings,
            )
            risk = compute_dv01_pv01(
                req.term_sheet,
                req.settlement_date,
                req.ytm,
                compounding=req.compounding,
                compounding_frequency=req.compounding_frequency,
                use_street_convention=req.use_street_convention,
                calendar=cal,
                fixings=req.fixings,
            )
            sens = analyze_yield_sensitivity(
                req.term_sheet,
                req.settlement_date,
                req.ytm,
                shock_bps_list=req.shock_bps_list,
                compounding=req.compounding,
                compounding_frequency=req.compounding_frequency,
                use_street_convention=req.use_street_convention,
                calendar=cal,
                fixings=req.fixings,
            )
            curve_risk = None
        else:
            if req.curve is None:
                raise ValidationError("pricing_method='CURVE' requires explicit 'curve' input")
            curve, snap_ref = _build_curve_from_input(req.curve, self.settings)
            curve_risk = compute_curve_effective_risk(
                req.term_sheet,
                req.settlement_date,
                curve,
                bump_bps=req.curve_bump_bps,
                credit_spread=req.credit_spread,
                calendar=cal,
                fixings=req.fixings,
            )
            snap_ref = snap_ref or curve.metadata.curve_id
            dur = None
            conv = None
            risk = None
            sens = None

        audit_rec = self.audit.record(
            instrument_id=req.term_sheet.bond_id,
            pricing_method=f"RISK_ANALYTICS_{req.pricing_method}",
            snapshot_reference=snap_ref,
            metadata={"currency": req.term_sheet.currency},
        )
        return BondAnalyticsResponse(
            calculation_id=audit_rec.calculation_id,
            timestamp=audit_rec.timestamp,
            bond_id=req.term_sheet.bond_id,
            currency=req.term_sheet.currency,
            pricing_method=req.pricing_method,
            duration=dur,
            convexity=conv,
            risk_measures=risk,
            sensitivity=sens,
            curve_effective_risk=curve_risk,
            audit_record=audit_rec,
        )

    def generate_cashflows(self, req: CashFlowsRequest) -> CashFlowsResponse:
        cal = _resolve_request_calendar(req.calendar_config)
        sched = generate_schedule(
            req.term_sheet,
            calendar=cal,
            fixings=req.fixings,
        )
        total_cpn = sum((cf.coupon_amount for cf in sched.cashflows), Decimal("0"))
        total_prin = sum((cf.principal_amount for cf in sched.cashflows), Decimal("0"))
        audit_rec = self.audit.record(
            instrument_id=req.term_sheet.bond_id,
            pricing_method="SCHEDULE_GENERATION",
            metadata={"periods": str(len(sched.cashflows))},
        )
        return CashFlowsResponse(
            calculation_id=audit_rec.calculation_id,
            timestamp=audit_rec.timestamp,
            schedule=sched,
            total_coupon=total_cpn,
            total_principal=total_prin,
            audit_record=audit_rec,
        )

    def validate_market_snapshot(
        self, req: MarketSnapshotValidateRequest
    ) -> MarketSnapshotResponse:
        if req.max_staleness_seconds is not None:
            validate_snapshot_freshness(
                req.snapshot, timedelta(seconds=req.max_staleness_seconds)
            )
        audit_rec = self.audit.record(
            instrument_id=req.snapshot.snapshot_id,
            pricing_method="MARKET_SNAPSHOT_VALIDATE",
            snapshot_reference=req.snapshot.snapshot_id,
            metadata={"quote_count": str(len(req.snapshot.quotes))},
        )
        return MarketSnapshotResponse(
            calculation_id=audit_rec.calculation_id,
            timestamp=audit_rec.timestamp,
            snapshot=req.snapshot,
            content_hash=req.snapshot.content_hash,
            quote_count=len(req.snapshot.quotes),
            audit_record=audit_rec,
        )

    def validate_curve(self, req: CurveValidateRequest) -> CurveValidateResponse:
        curve, snap_ref = _build_curve_from_input(req.curve, self.settings)
        segments: list[ForwardSegment] = []
        for idx in range(len(curve.nodes) - 1):
            d1 = curve.nodes[idx].maturity_date
            d2 = curve.nodes[idx + 1].maturity_date
            segments.append(
                ForwardSegment(
                    start_date=d1,
                    end_date=d2,
                    simple_forward=curve.forward_rate(
                        d1, d2, forward_compounding=ForwardCompounding.SIMPLE
                    ),
                    periodic_annual_forward=curve.forward_rate(
                        d1,
                        d2,
                        forward_compounding=ForwardCompounding.PERIODIC,
                        compounding_frequency=1,
                    ),
                    continuous_forward=curve.forward_rate(
                        d1, d2, forward_compounding=ForwardCompounding.CONTINUOUS
                    ),
                )
            )

        audit_rec = self.audit.record(
            instrument_id=curve.metadata.curve_id,
            pricing_method="CURVE_VALIDATE",
            snapshot_reference=snap_ref,
            metadata={"nodes": str(len(curve.nodes))},
        )
        return CurveValidateResponse(
            calculation_id=audit_rec.calculation_id,
            timestamp=audit_rec.timestamp,
            metadata=curve.metadata,
            nodes=curve.nodes,
            forward_segments=tuple(segments),
            audit_record=audit_rec,
        )

    def price_with_curve(self, req: CurvePriceRequest) -> BondPriceResponse:
        return self.price_bond(
            BondPriceRequest(
                term_sheet=req.term_sheet,
                settlement_date=req.settlement_date,
                pricing_method="CURVE",
                curve=req.curve,
                credit_spread=req.credit_spread,
                calendar_config=req.calendar_config,
                fixings=req.fixings,
                quantize_output=req.quantize_output,
            )
        )

    def price_bonds_batch(self, req: BatchBondPriceRequest) -> BatchBondPriceResponse:
        if len(req.items) > self.settings.max_batch_size:
            raise ValidationError(
                f"Batch size ({len(req.items)}) exceeds configured maximum ({self.settings.max_batch_size})"
            )

        curve_cache: dict[str, tuple[YieldCurve, str | None]] = {}
        prepared_items: list[tuple[int, BatchPriceItem, str | None]] = []
        pre_failures: dict[int, BatchBondItemResponse] = {}

        for idx, item_req in enumerate(req.items):
            try:
                cal = _resolve_request_calendar(item_req.calendar_config)
                curve_obj: YieldCurve | None = None
                snap_ref: str | None = None
                if item_req.pricing_method == "CURVE":
                    if item_req.curve is None:
                        raise ValidationError("pricing_method='CURVE' requires explicit 'curve' input")
                    cache_key = item_req.curve.model_dump_json()
                    if cache_key in curve_cache:
                        curve_obj, snap_ref = curve_cache[cache_key]
                    else:
                        curve_obj, snap_ref = _build_curve_from_input(item_req.curve, self.settings)
                        curve_cache[cache_key] = (curve_obj, snap_ref)
                domain_item = BatchPriceItem(
                    term_sheet=item_req.term_sheet,
                    settlement_date=item_req.settlement_date,
                    pricing_method=item_req.pricing_method,
                    ytm=item_req.ytm,
                    compounding=item_req.compounding,
                    compounding_frequency=item_req.compounding_frequency,
                    use_street_convention=item_req.use_street_convention,
                    curve=curve_obj,
                    credit_spread=item_req.credit_spread,
                    calendar=cal,
                    fixings=item_req.fixings,
                    quantize_output=item_req.quantize_output,
                )
                prepared_items.append((idx, domain_item, snap_ref))
            except BondForgeError as exc:
                if req.failure_policy == BatchFailurePolicy.ALL_OR_NOTHING:
                    raise
                err_code = "CURVE_ARBITRAGE_ERROR" if isinstance(exc, CurveArbitrageError) else "VALIDATION_ERROR"
                pre_failures[idx] = BatchBondItemResponse(
                    index=idx,
                    bond_id=item_req.term_sheet.bond_id,
                    status="FAILED",
                    error_code=err_code,
                    error_message=str(exc),
                )

        batch_summary = (
            price_batch(
                [p[1] for p in prepared_items],
                failure_policy=req.failure_policy,
                execution_mode=req.execution_mode,
                max_workers=req.max_workers,
                max_batch_size=self.settings.max_batch_size,
            )
            if prepared_items
            else None
        )

        batch_audit = self.audit.record(
            instrument_id=f"BATCH_{len(req.items)}",
            pricing_method=f"BATCH_{req.execution_mode.value}_{req.failure_policy.value}",
            metadata={"total_items": str(len(req.items))},
        )

        ordered_responses: list[BatchBondItemResponse | None] = [None] * len(req.items)
        for idx, fail_resp in pre_failures.items():
            ordered_responses[idx] = fail_resp

        if batch_summary is not None:
            for local_idx, outcome in enumerate(batch_summary.items):
                orig_idx, orig_domain, snap_ref = prepared_items[local_idx]
                if outcome.status == "SUCCESS" and outcome.result is not None:
                    priced = outcome.result
                    item_audit = AuditRecord(
                        calculation_id=f"{batch_audit.calculation_id}-{orig_idx}",
                        instrument_id=priced.bond_id,
                        timestamp=batch_audit.timestamp,
                        pricing_method=f"BATCH_{orig_domain.pricing_method}",
                        snapshot_reference=snap_ref,
                        metadata={"batch_index": str(orig_idx)},
                    )
                    ordered_responses[orig_idx] = BatchBondItemResponse(
                        index=orig_idx,
                        bond_id=priced.bond_id,
                        status="SUCCESS",
                        result=BondPriceResponse(
                            calculation_id=item_audit.calculation_id,
                            timestamp=batch_audit.timestamp,
                            bond_id=priced.bond_id,
                            currency=orig_domain.term_sheet.currency,
                            settlement_date=priced.settlement_date,
                            pricing_method=orig_domain.pricing_method,
                            dirty_price=priced.dirty_price,
                            clean_price=priced.clean_price,
                            accrued_interest=priced.accrued_interest,
                            ytm=priced.ytm,
                            compounding=priced.compounding,
                            day_count=priced.day_count,
                            precision_mode=priced.precision_mode,
                            remaining_cashflows=priced.remaining_cashflows,
                            is_ex_dividend=priced.is_ex_dividend,
                            provenance=priced.provenance,
                            audit_record=item_audit,
                        ),
                    )
                else:
                    ordered_responses[orig_idx] = BatchBondItemResponse(
                        index=orig_idx,
                        bond_id=outcome.bond_id,
                        status="FAILED",
                        error_code=outcome.error_code,
                        error_message=outcome.error_message,
                    )

        final_items = tuple(r for r in ordered_responses if r is not None)
        succeeded = sum(1 for r in final_items if r.status == "SUCCESS")
        failed = len(final_items) - succeeded
        elapsed_ms = batch_summary.elapsed_ms if batch_summary is not None else 0.0
        throughput = batch_summary.throughput_per_sec if batch_summary is not None else 0.0
        workers_used = batch_summary.workers_used if batch_summary is not None else 1

        return BatchBondPriceResponse(
            calculation_id=batch_audit.calculation_id,
            timestamp=batch_audit.timestamp,
            total_items=len(final_items),
            succeeded=succeeded,
            failed=failed,
            failure_policy=req.failure_policy,
            execution_mode=req.execution_mode,
            workers_used=workers_used,
            elapsed_ms=elapsed_ms,
            throughput_per_sec=throughput,
            items=final_items,
            audit_record=batch_audit,
        )

    def evaluate_demand(self, req: DemandElasticityRequest) -> DemandElasticityResponse:
        if req.dataset is not None and len(req.dataset.observations) > self.settings.max_demand_observations:
            raise ValidationError(
                f"Demand observations exceed max limit {self.settings.max_demand_observations}"
            )

        arc_res = None
        if req.arc_pair is not None:
            arc_res = compute_arc_elasticity(
                req.arc_pair[0], req.arc_pair[1], bond_id=req.bond_id
            )

        availability = assess_demand_availability(
            req.dataset, min_observations=req.min_observations
        )
        log_log_res = None
        val_res = None

        if req.dataset is not None:
            if not availability.elasticity_available:
                if not req.allow_unavailable:
                    raise ValidationError(availability.reason)
            else:
                log_log_res = estimate_log_log_elasticity(
                    req.dataset,
                    min_observations=req.min_observations,
                    confidence_level=req.confidence_level,
                )
                if req.run_holdout_validation:
                    val_res = validate_demand_model(
                        req.dataset,
                        train_fraction=req.train_fraction,
                        min_train_observations=req.min_observations,
                        confidence_level=req.confidence_level,
                    )

        target_id = req.dataset.bond_id if req.dataset is not None else req.bond_id
        audit_rec = self.audit.record(
            instrument_id=target_id,
            pricing_method="DEMAND_ELASTICITY",
            snapshot_reference=req.dataset.dataset_id if req.dataset else None,
            metadata={"elasticity_available": str(availability.elasticity_available)},
        )
        return DemandElasticityResponse(
            calculation_id=audit_rec.calculation_id,
            timestamp=audit_rec.timestamp,
            availability=availability,
            arc_result=arc_res,
            log_log_result=log_log_res,
            validation_result=val_res,
            audit_record=audit_rec,
        )

    def load_demo_datasets(self) -> dict[str, Any]:
        """Load explicitly labelled demo JSON fixtures from data_dir (for UI demonstration only)."""
        data_dir = self.settings.data_dir
        payload: dict[str, Any] = {}
        for key, filename in (
            ("bonds", "sample_bonds.json"),
            ("market_snapshot", "sample_market_snapshot.json"),
            ("synthetic_demand", "sample_demand_synthetic.json"),
        ):
            fpath = data_dir / filename
            if fpath.exists():
                payload[key] = json.loads(fpath.read_text(encoding="utf-8"))
        return payload
