"""Pydantic v2 API request, response, error, and audit schemas for BONDForge."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from bondforge.analytics import (
    ConvexityResult,
    CurveEffectiveRiskResult,
    DurationResult,
    RiskMeasureResult,
    SensitivityResult,
    YieldResult,
)
from bondforge.batch import BatchExecutionMode, BatchFailurePolicy
from bondforge.demand import (
    ArcElasticityResult,
    DemandAvailabilityStatus,
    DemandDataset,
    DemandObservation,
    DemandValidationResult,
    LogLogElasticityResult,
)
from bondforge.market_data import MarketSnapshot
from bondforge.models import (
    BondSchedule,
    BondTermSheet,
    CompoundingConvention,
    DayCountConvention,
    PrecisionMode,
    PriceQuoteType,
)
from bondforge.yield_curve import (
    CurveConstructionConfig,
    CurveMetadata,
    CurveNode,
)


class APIErrorResponse(BaseModel):
    """Structured non-leaking error payload returned by FastAPI exception handlers."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    error_code: str
    message: str
    detail: Any | None = None


class AuditRecord(BaseModel):
    """Structured calculation audit record for traceability."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    calculation_id: str
    instrument_id: str
    timestamp: datetime
    pricing_method: str
    snapshot_reference: str | None = None
    metadata: dict[str, str] = Field(default_factory=dict)


class AuditSummaryResponse(BaseModel):
    """Summary of recent engine calculation audit records."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    total_calculations: int
    recent_records: tuple[AuditRecord, ...]


class HealthResponse(BaseModel):
    """Service health and engine module readiness payload."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["ok"]
    version: str
    engine_available: bool
    modules: tuple[str, ...]


class CalendarConfigInput(BaseModel):
    """Explicit holiday calendar definition passed in API requests."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    calendar_id: str = Field(min_length=1, max_length=32)
    holidays: tuple[date, ...] = Field(default=(), max_length=2000)
    weekend_days: tuple[int, ...] = Field(default=(5, 6), max_length=6)


class CurveNodeInput(BaseModel):
    """Single curve node input (maturity date and rate or discount factor)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    maturity_date: date
    value: Decimal
    source_instrument_id: str | None = None


class CurveInput(BaseModel):
    """Yield curve construction input via zero nodes, discount nodes, or a MarketSnapshot."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    config: CurveConstructionConfig
    zero_nodes: tuple[CurveNodeInput, ...] = Field(default=(), max_length=250)
    df_nodes: tuple[CurveNodeInput, ...] = Field(default=(), max_length=250)
    snapshot: MarketSnapshot | None = None


class BondPriceRequest(BaseModel):
    """Request schema for flat-YTM or curve-based deterministic bond pricing."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    term_sheet: BondTermSheet
    settlement_date: date
    pricing_method: Literal["YTM", "CURVE"] = "YTM"
    ytm: Decimal | None = None
    compounding: CompoundingConvention = CompoundingConvention.PERIODIC
    compounding_frequency: int | None = Field(default=None, gt=0, le=365)
    use_street_convention: bool = True
    curve: CurveInput | None = None
    credit_spread: Decimal = Decimal("0")
    calendar_config: CalendarConfigInput | None = None
    fixings: dict[date, Decimal] | None = None
    quantize_output: bool = False


class BondPriceResponse(BaseModel):
    """Deterministic bond pricing response with calculation audit record."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    calculation_id: str
    timestamp: datetime
    bond_id: str
    currency: str
    settlement_date: date
    pricing_method: Literal["YTM", "CURVE"]
    dirty_price: Decimal
    clean_price: Decimal
    accrued_interest: Decimal
    ytm: Decimal | None = None
    compounding: CompoundingConvention
    day_count: DayCountConvention
    precision_mode: PrecisionMode
    remaining_cashflows: int
    is_ex_dividend: bool
    provenance: dict[str, str]
    audit_record: AuditRecord


class YieldAnalyticsRequest(BaseModel):
    """Request schema for YTM, YTC, YTP, and YTW analytics."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    term_sheet: BondTermSheet
    settlement_date: date
    target_price: Decimal
    quote_type: PriceQuoteType = PriceQuoteType.CLEAN
    compounding: CompoundingConvention = CompoundingConvention.PERIODIC
    compounding_frequency: int | None = Field(default=None, gt=0, le=365)
    use_street_convention: bool = True
    calendar_config: CalendarConfigInput | None = None
    fixings: dict[date, Decimal] | None = None


class YieldAnalyticsResponse(BaseModel):
    """Yield analytics response payload."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    calculation_id: str
    timestamp: datetime
    result: YieldResult
    audit_record: AuditRecord


class BondAnalyticsRequest(BaseModel):
    """Request schema for duration, convexity, DV01/PV01, shock matrix, and curve risk."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    term_sheet: BondTermSheet
    settlement_date: date
    pricing_method: Literal["YTM", "CURVE"] = "YTM"
    ytm: Decimal | None = None
    compounding: CompoundingConvention = CompoundingConvention.PERIODIC
    compounding_frequency: int | None = Field(default=None, gt=0, le=365)
    use_street_convention: bool = True
    shock_bps_list: tuple[Decimal, ...] = Field(
        default=(
            Decimal("-100"),
            Decimal("-50"),
            Decimal("-25"),
            Decimal("0"),
            Decimal("25"),
            Decimal("50"),
            Decimal("100"),
        ),
        min_length=1,
        max_length=100,
    )
    curve: CurveInput | None = None
    curve_bump_bps: Decimal = Field(default=Decimal("10"), gt=Decimal("0"))
    credit_spread: Decimal = Decimal("0")
    calendar_config: CalendarConfigInput | None = None
    fixings: dict[date, Decimal] | None = None


class BondAnalyticsResponse(BaseModel):
    """Combined bond risk analytics response."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    calculation_id: str
    timestamp: datetime
    bond_id: str
    currency: str
    pricing_method: Literal["YTM", "CURVE"]
    duration: DurationResult | None = None
    convexity: ConvexityResult | None = None
    risk_measures: RiskMeasureResult | None = None
    sensitivity: SensitivityResult | None = None
    curve_effective_risk: CurveEffectiveRiskResult | None = None
    audit_record: AuditRecord


class CashFlowsRequest(BaseModel):
    """Request schema for deterministic cash-flow schedule generation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    term_sheet: BondTermSheet
    calendar_config: CalendarConfigInput | None = None
    fixings: dict[date, Decimal] | None = None


class CashFlowsResponse(BaseModel):
    """Generated cash-flow schedule with summary totals and audit record."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    calculation_id: str
    timestamp: datetime
    schedule: BondSchedule
    total_coupon: Decimal
    total_principal: Decimal
    audit_record: AuditRecord


class MarketSnapshotValidateRequest(BaseModel):
    """Request schema to validate an immutable MarketSnapshot payload."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    snapshot: MarketSnapshot
    max_staleness_seconds: int | None = Field(default=None, ge=0)


class MarketSnapshotResponse(BaseModel):
    """Validated market snapshot response with reproducibility hash."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    calculation_id: str
    timestamp: datetime
    snapshot: MarketSnapshot
    content_hash: str
    quote_count: int
    audit_record: AuditRecord


class ForwardSegment(BaseModel):
    """Adjacent-node implied forward rates across a validated curve."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    start_date: date
    end_date: date
    simple_forward: Decimal
    periodic_annual_forward: Decimal
    continuous_forward: Decimal


class CurveValidateRequest(BaseModel):
    """Request schema to construct and validate a YieldCurve."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    curve: CurveInput


class CurveValidateResponse(BaseModel):
    """Validated yield curve nodes, metadata, and segment forward rates."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    calculation_id: str
    timestamp: datetime
    metadata: CurveMetadata
    nodes: tuple[CurveNode, ...]
    forward_segments: tuple[ForwardSegment, ...]
    audit_record: AuditRecord


class CurvePriceRequest(BaseModel):
    """Dedicated curve-based bond pricing request."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    term_sheet: BondTermSheet
    settlement_date: date
    curve: CurveInput
    credit_spread: Decimal = Decimal("0")
    calendar_config: CalendarConfigInput | None = None
    fixings: dict[date, Decimal] | None = None
    quantize_output: bool = False


class DemandElasticityRequest(BaseModel):
    """Request schema for empirical arc elasticity and log-log demand regression."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    arc_pair: tuple[DemandObservation, DemandObservation] | None = None
    bond_id: str = "UNSPECIFIED"
    dataset: DemandDataset | None = None
    min_observations: int = Field(default=5, ge=3, le=1000)
    confidence_level: float = Field(default=0.95, gt=0.0, lt=1.0)
    run_holdout_validation: bool = False
    train_fraction: float = Field(default=0.75, ge=0.1, le=0.95)
    allow_unavailable: bool = True


class DemandElasticityResponse(BaseModel):
    """Empirical demand elasticity response preserving explicit availability status."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    calculation_id: str
    timestamp: datetime
    availability: DemandAvailabilityStatus
    arc_result: ArcElasticityResult | None = None
    log_log_result: LogLogElasticityResult | None = None
    validation_result: DemandValidationResult | None = None
    audit_record: AuditRecord


class BatchBondPriceRequest(BaseModel):
    """Request schema for multi-instrument deterministic batch bond pricing."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    items: tuple[BondPriceRequest, ...] = Field(min_length=1)
    failure_policy: BatchFailurePolicy = BatchFailurePolicy.PARTIAL
    execution_mode: BatchExecutionMode = BatchExecutionMode.SEQUENTIAL
    max_workers: int = Field(default=4, ge=1, le=16)


class BatchBondItemResponse(BaseModel):
    """Per-instrument outcome within a batch pricing API response."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    index: int
    bond_id: str
    status: Literal["SUCCESS", "FAILED"]
    result: BondPriceResponse | None = None
    error_code: str | None = None
    error_message: str | None = None


class BatchBondPriceResponse(BaseModel):
    """Ordered batch pricing API response with summary and audit metadata."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    calculation_id: str
    timestamp: datetime
    total_items: int
    succeeded: int
    failed: int
    failure_policy: BatchFailurePolicy
    execution_mode: BatchExecutionMode
    workers_used: int
    elapsed_ms: float
    throughput_per_sec: float
    items: tuple[BatchBondItemResponse, ...]
    audit_record: AuditRecord
