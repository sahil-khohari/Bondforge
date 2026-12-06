"""Deterministic batch pricing engine supporting sequential and bounded parallel execution."""

from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Literal, Mapping, Sequence

from pydantic import BaseModel, ConfigDict, Field

from bondforge.calendars import HolidayCalendar
from bondforge.exceptions import (
    BondForgeError,
    ConvergenceError,
    CurveArbitrageError,
    ValidationError,
)
from bondforge.models import BondTermSheet, CompoundingConvention, PricingResult
from bondforge.pricing import price_from_curve, price_from_yield
from bondforge.yield_curve import YieldCurve

MAX_BATCH_WORKERS = 16


class BatchFailurePolicy(str, Enum):
    """Error-handling policy for individual item failures within a batch."""

    PARTIAL = "PARTIAL"
    ALL_OR_NOTHING = "ALL_OR_NOTHING"


class BatchExecutionMode(str, Enum):
    """Execution strategy for evaluating independent batch items."""

    SEQUENTIAL = "SEQUENTIAL"
    PARALLEL = "PARALLEL"


class BatchPriceItem(BaseModel):
    """Single immutable pricing specification inside a batch workload."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    term_sheet: BondTermSheet
    settlement_date: date
    pricing_method: Literal["YTM", "CURVE"] = "YTM"
    ytm: Decimal | None = None
    compounding: CompoundingConvention = CompoundingConvention.PERIODIC
    compounding_frequency: int | None = None
    use_street_convention: bool = True
    curve: YieldCurve | None = None
    credit_spread: Decimal = Decimal("0")
    calendar: HolidayCalendar | None = None
    fixings: dict[date, Decimal] | None = None
    quantize_output: bool = False


class BatchItemOutcome(BaseModel):
    """Per-instrument outcome preserving submission index and failure diagnostics."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    index: int
    bond_id: str
    status: Literal["SUCCESS", "FAILED"]
    result: PricingResult | None = None
    error_code: str | None = None
    error_message: str | None = None


class BatchPricingSummary(BaseModel):
    """Ordered batch valuation summary with throughput and failure metadata."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    total_items: int
    succeeded: int
    failed: int
    failure_policy: BatchFailurePolicy
    execution_mode: BatchExecutionMode
    workers_used: int
    elapsed_ms: float
    throughput_per_sec: float
    items: tuple[BatchItemOutcome, ...]


def _classify_error(exc: Exception) -> str:
    if isinstance(exc, CurveArbitrageError):
        return "CURVE_ARBITRAGE_ERROR"
    if isinstance(exc, ConvergenceError):
        return "CONVERGENCE_ERROR"
    if isinstance(exc, ValidationError):
        return "VALIDATION_ERROR"
    if isinstance(exc, BondForgeError):
        return "ENGINE_ERROR"
    return "UNEXPECTED_ERROR"


def _evaluate_single_item(idx: int, item: BatchPriceItem) -> BatchItemOutcome:
    try:
        if item.pricing_method == "YTM":
            if item.ytm is None:
                raise ValidationError("pricing_method='YTM' requires explicit 'ytm'")
            priced = price_from_yield(
                item.term_sheet,
                item.settlement_date,
                item.ytm,
                compounding=item.compounding,
                compounding_frequency=item.compounding_frequency,
                use_street_convention=item.use_street_convention,
                calendar=item.calendar,
                fixings=item.fixings,
                quantize_output=item.quantize_output,
            )
        elif item.pricing_method == "CURVE":
            if item.curve is None:
                raise ValidationError("pricing_method='CURVE' requires explicit 'curve'")
            priced = price_from_curve(
                item.term_sheet,
                item.settlement_date,
                item.curve,
                credit_spread=item.credit_spread,
                calendar=item.calendar,
                fixings=item.fixings,
                quantize_output=item.quantize_output,
            )
        else:
            raise ValidationError(f"Unsupported pricing_method: {item.pricing_method!r}")

        return BatchItemOutcome(
            index=idx,
            bond_id=item.term_sheet.bond_id,
            status="SUCCESS",
            result=priced,
        )
    except BondForgeError as exc:
        return BatchItemOutcome(
            index=idx,
            bond_id=item.term_sheet.bond_id,
            status="FAILED",
            error_code=_classify_error(exc),
            error_message=str(exc),
        )


def price_batch(
    items: Sequence[BatchPriceItem],
    *,
    failure_policy: BatchFailurePolicy = BatchFailurePolicy.PARTIAL,
    execution_mode: BatchExecutionMode = BatchExecutionMode.SEQUENTIAL,
    max_workers: int = 4,
    max_batch_size: int = 1000,
) -> BatchPricingSummary:
    """Deterministically price a batch of independent bond requests, preserving order."""
    if not items:
        raise ValidationError("Batch pricing requires at least one item")
    if len(items) > max_batch_size:
        raise ValidationError(
            f"Batch size ({len(items)}) exceeds configured maximum ({max_batch_size})"
        )
    if max_workers < 1:
        raise ValidationError("max_workers must be >= 1")

    bounded_workers = 1 if execution_mode == BatchExecutionMode.SEQUENTIAL else min(
        max_workers, len(items), MAX_BATCH_WORKERS, max(1, os.cpu_count() or 4)
    )

    t0 = time.perf_counter()
    if execution_mode == BatchExecutionMode.SEQUENTIAL or bounded_workers == 1:
        outcomes = [_evaluate_single_item(idx, item) for idx, item in enumerate(items)]
    else:
        with ThreadPoolExecutor(max_workers=bounded_workers) as pool:
            outcomes = list(
                pool.map(lambda pair: _evaluate_single_item(pair[0], pair[1]), enumerate(items))
            )
    elapsed_s = time.perf_counter() - t0

    if failure_policy == BatchFailurePolicy.ALL_OR_NOTHING:
        first_fail = next((o for o in outcomes if o.status == "FAILED"), None)
        if first_fail is not None:
            raise ValidationError(
                f"Batch ALL_OR_NOTHING aborted at index {first_fail.index} "
                f"({first_fail.bond_id}): [{first_fail.error_code}] {first_fail.error_message}"
            )

    succeeded = sum(1 for o in outcomes if o.status == "SUCCESS")
    failed = len(outcomes) - succeeded
    throughput = len(outcomes) / elapsed_s if elapsed_s > 0.0 else 0.0

    return BatchPricingSummary(
        total_items=len(outcomes),
        succeeded=succeeded,
        failed=failed,
        failure_policy=failure_policy,
        execution_mode=execution_mode,
        workers_used=bounded_workers,
        elapsed_ms=elapsed_s * 1000.0,
        throughput_per_sec=throughput,
        items=tuple(outcomes),
    )
