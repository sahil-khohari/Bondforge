"""Deterministic Market Data models, snapshot validation, and JSON/CSV ingestion (Phase 3 Part A)."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from enum import Enum
from pathlib import Path
from typing import Iterable

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from bondforge.conventions import add_months
from bondforge.exceptions import ValidationError


class InstrumentType(str, Enum):
    """Supported fixed-income market quote instrument classifications."""

    DEPOSIT = "DEPOSIT"
    TREASURY_BILL = "TREASURY_BILL"
    ZERO_BOND = "ZERO_BOND"
    GOVT_BOND = "GOVT_BOND"
    CORPORATE_BOND = "CORPORATE_BOND"
    SWAP = "SWAP"
    OIS = "OIS"
    CREDIT_SPREAD = "CREDIT_SPREAD"


class QuoteConvention(str, Enum):
    """Market quotation basis for an observed quote."""

    ZERO_RATE = "ZERO_RATE"
    DISCOUNT_FACTOR = "DISCOUNT_FACTOR"
    DEPOSIT_RATE = "DEPOSIT_RATE"
    PAR_YIELD = "PAR_YIELD"
    SPREAD_BPS = "SPREAD_BPS"


_TENOR_RE = re.compile(r"^(\d+)([DWMY])$", re.IGNORECASE)


def parse_tenor_to_maturity(observation_date: date, tenor_label: str) -> date:
    """Resolve an explicit tenor label (e.g., '90D', '6M', '2Y') from observation_date."""
    match = _TENOR_RE.match(tenor_label.strip())
    if not match:
        raise ValidationError(f"Invalid tenor label: {tenor_label!r} (expected e.g. '30D', '6M', '5Y')")
    qty = int(match.group(1))
    unit = match.group(2).upper()
    if qty <= 0:
        raise ValidationError(f"Tenor quantity must be positive, got {tenor_label!r}")
    if unit == "D":
        return observation_date + timedelta(days=qty)
    if unit == "W":
        return observation_date + timedelta(weeks=qty)
    if unit == "M":
        return add_months(observation_date, qty, preserve_eom=True)
    return add_months(observation_date, qty * 12, preserve_eom=True)


class MarketQuote(BaseModel):
    """Immutable market quote observation with strict quote/maturity/currency validation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    instrument_id: str = Field(min_length=1, max_length=128)
    instrument_type: InstrumentType
    currency: str = Field(min_length=3, max_length=3)
    observation_date: date
    observed_at: datetime
    maturity_date: date | None = None
    tenor_days: int | None = Field(default=None, gt=0)
    tenor_label: str | None = None
    quote_convention: QuoteConvention
    bid_rate: Decimal | None = None
    mid_rate: Decimal | None = None
    ask_rate: Decimal | None = None
    source: str = Field(min_length=1, max_length=128)

    @field_validator("currency")
    @classmethod
    def _normalize_currency(cls, value: str) -> str:
        return value.upper()

    @field_validator("bid_rate", "mid_rate", "ask_rate")
    @classmethod
    def _validate_finite_rate(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and not value.is_finite():
            raise ValueError(f"Market rate must be finite, got {value}")
        return value

    @model_validator(mode="after")
    def _validate_quote(self) -> MarketQuote:
        # Resolve maturity_date from tenor_days or tenor_label if omitted
        resolved_maturity = self.maturity_date
        if resolved_maturity is None:
            if self.tenor_days is not None:
                resolved_maturity = self.observation_date + timedelta(days=self.tenor_days)
            elif self.tenor_label is not None:
                resolved_maturity = parse_tenor_to_maturity(self.observation_date, self.tenor_label)
            else:
                raise ValueError(
                    "MarketQuote requires maturity_date, tenor_days, or tenor_label"
                )
            object.__setattr__(self, "maturity_date", resolved_maturity)

        if resolved_maturity <= self.observation_date:
            raise ValueError(
                f"maturity_date ({resolved_maturity}) must be strictly after "
                f"observation_date ({self.observation_date})"
            )

        if self.tenor_days is not None:
            actual_days = (resolved_maturity - self.observation_date).days
            if actual_days != self.tenor_days:
                raise ValueError(
                    f"Inconsistent tenor_days ({self.tenor_days}) vs "
                    f"maturity_date - observation_date ({actual_days})"
                )

        # Never silently fabricate missing observations: need mid_rate OR both bid and ask
        if self.mid_rate is None and (self.bid_rate is None or self.ask_rate is None):
            raise ValueError(
                f"MarketQuote {self.instrument_id!r} missing observation: provide mid_rate or both bid_rate and ask_rate"
            )

        if self.bid_rate is not None and self.ask_rate is not None and self.bid_rate > self.ask_rate:
            raise ValueError(
                f"Invalid quote spread for {self.instrument_id!r}: bid_rate ({self.bid_rate}) > ask_rate ({self.ask_rate})"
            )

        if self.mid_rate is not None:
            if self.bid_rate is not None and self.mid_rate < self.bid_rate:
                raise ValueError(
                    f"Invalid quote for {self.instrument_id!r}: mid_rate ({self.mid_rate}) < bid_rate ({self.bid_rate})"
                )
            if self.ask_rate is not None and self.mid_rate > self.ask_rate:
                raise ValueError(
                    f"Invalid quote for {self.instrument_id!r}: mid_rate ({self.mid_rate}) > ask_rate ({self.ask_rate})"
                )

        if self.quote_convention == QuoteConvention.DISCOUNT_FACTOR:
            for label, val in (
                ("bid_rate", self.bid_rate),
                ("mid_rate", self.mid_rate),
                ("ask_rate", self.ask_rate),
            ):
                if val is not None and val <= Decimal("0"):
                    raise ValueError(
                        f"DISCOUNT_FACTOR quote {label} for {self.instrument_id!r} must be strictly positive, got {val}"
                    )

        return self

    @property
    def effective_mid(self) -> Decimal:
        """Return explicit mid_rate or exact arithmetic midpoint of bid and ask."""
        if self.mid_rate is not None:
            return self.mid_rate
        assert self.bid_rate is not None and self.ask_rate is not None
        return (self.bid_rate + self.ask_rate) / Decimal("2")


class MarketSnapshot(BaseModel):
    """Immutable, reproducible point-in-time market data snapshot."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    snapshot_id: str = Field(min_length=1, max_length=128)
    as_of: datetime
    valuation_date: date
    currency: str = Field(min_length=3, max_length=3)
    quotes: tuple[MarketQuote, ...]
    max_staleness_seconds: int | None = Field(default=None, ge=0)

    @field_validator("currency")
    @classmethod
    def _normalize_currency(cls, value: str) -> str:
        return value.upper()

    @model_validator(mode="after")
    def _validate_snapshot(self) -> MarketSnapshot:
        if not self.quotes:
            raise ValueError("MarketSnapshot must contain at least one MarketQuote")

        seen_ids: set[str] = set()
        for quote in self.quotes:
            if quote.instrument_id in seen_ids:
                raise ValueError(f"Duplicate instrument_id in MarketSnapshot: {quote.instrument_id!r}")
            seen_ids.add(quote.instrument_id)

            if quote.currency != self.currency:
                raise ValueError(
                    f"Currency mismatch for {quote.instrument_id!r}: "
                    f"expected {self.currency}, got {quote.currency}"
                )

            _check_quote_timestamps(quote, self.as_of, self.max_staleness_seconds)

        return self

    @property
    def content_hash(self) -> str:
        """Deterministic SHA-256 fingerprint of the snapshot payload for reproducibility audits."""
        canonical = self.model_dump_json()
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _check_quote_timestamps(
    quote: MarketQuote,
    as_of: datetime,
    max_staleness_seconds: int | None,
) -> None:
    if (quote.observed_at.tzinfo is None) != (as_of.tzinfo is None):
        raise ValueError(
            f"Timezone awareness mismatch between quote {quote.instrument_id!r} observed_at and snapshot as_of"
        )
    if quote.observed_at > as_of:
        raise ValueError(
            f"Quote {quote.instrument_id!r} observed_at ({quote.observed_at}) "
            f"cannot be after snapshot as_of ({as_of})"
        )
    if max_staleness_seconds is not None:
        age_seconds = (as_of - quote.observed_at).total_seconds()
        if age_seconds > max_staleness_seconds:
            raise ValueError(
                f"Stale quote {quote.instrument_id!r}: age {age_seconds:.1f}s exceeds "
                f"max_staleness_seconds={max_staleness_seconds}"
            )


def validate_snapshot_freshness(
    snapshot: MarketSnapshot,
    max_staleness: timedelta,
    *,
    reference_time: datetime | None = None,
) -> None:
    """Validate that all quotes in a MarketSnapshot satisfy a strict staleness bound."""
    ref_dt = reference_time or snapshot.as_of
    max_sec = int(max_staleness.total_seconds())
    if max_sec < 0:
        raise ValidationError("max_staleness must be non-negative")
    try:
        for quote in snapshot.quotes:
            _check_quote_timestamps(quote, ref_dt, max_sec)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc


def build_market_snapshot(
    *,
    snapshot_id: str,
    as_of: datetime,
    valuation_date: date,
    currency: str,
    quotes: Iterable[MarketQuote],
    max_staleness_seconds: int | None = None,
) -> MarketSnapshot:
    """Construct a validated immutable MarketSnapshot, sorting quotes deterministically by maturity/id."""
    ordered = tuple(
        sorted(
            quotes,
            key=lambda q: (q.maturity_date or date.max, q.instrument_id),
        )
    )
    try:
        return MarketSnapshot(
            snapshot_id=snapshot_id,
            as_of=as_of,
            valuation_date=valuation_date,
            currency=currency,
            quotes=ordered,
            max_staleness_seconds=max_staleness_seconds,
        )
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc


def load_market_snapshot_json(source: Path | str) -> MarketSnapshot:
    """Load and strictly validate a MarketSnapshot from a JSON file path or JSON string."""
    try:
        if isinstance(source, Path) or (isinstance(source, str) and not source.lstrip().startswith("{")):
            raw_text = Path(source).read_text(encoding="utf-8")
        else:
            raw_text = source
        payload = json.loads(raw_text)
        snapshot = MarketSnapshot.model_validate(payload)
        return build_market_snapshot(
            snapshot_id=snapshot.snapshot_id,
            as_of=snapshot.as_of,
            valuation_date=snapshot.valuation_date,
            currency=snapshot.currency,
            quotes=snapshot.quotes,
            max_staleness_seconds=snapshot.max_staleness_seconds,
        )
    except Exception as exc:
        if isinstance(exc, ValidationError):
            raise
        raise ValidationError(f"Failed to load JSON market snapshot: {exc}") from exc


def _opt_decimal(raw: str | None) -> Decimal | None:
    if raw is None:
        return None
    stripped = raw.strip()
    if stripped == "":
        return None
    try:
        return Decimal(stripped)
    except InvalidOperation as exc:
        raise ValidationError(f"Invalid Decimal value in CSV: {raw!r}") from exc


def load_market_snapshot_csv(
    source: Path | str,
    *,
    snapshot_id: str,
    as_of: datetime,
    valuation_date: date,
    currency: str,
    max_staleness_seconds: int | None = None,
) -> MarketSnapshot:
    """Load and strictly validate a MarketSnapshot from a CSV file path or CSV content."""
    try:
        if isinstance(source, Path) or (
            isinstance(source, str) and "\n" not in source and source.endswith(".csv")
        ):
            text = Path(source).read_text(encoding="utf-8")
        else:
            text = source

        reader = csv.DictReader(io.StringIO(text))
        if reader.fieldnames is None:
            raise ValidationError("CSV market snapshot is empty or missing header row")

        quotes: list[MarketQuote] = []
        for row in reader:
            mat_raw = (row.get("maturity_date") or "").strip()
            tenor_days_raw = (row.get("tenor_days") or "").strip()
            tenor_label_raw = (row.get("tenor_label") or "").strip()
            quotes.append(
                MarketQuote(
                    instrument_id=row["instrument_id"].strip(),
                    instrument_type=InstrumentType(row["instrument_type"].strip()),
                    currency=row["currency"].strip(),
                    observation_date=date.fromisoformat(row["observation_date"].strip()),
                    observed_at=datetime.fromisoformat(row["observed_at"].strip()),
                    maturity_date=date.fromisoformat(mat_raw) if mat_raw else None,
                    tenor_days=int(tenor_days_raw) if tenor_days_raw else None,
                    tenor_label=tenor_label_raw or None,
                    quote_convention=QuoteConvention(row["quote_convention"].strip()),
                    bid_rate=_opt_decimal(row.get("bid_rate")),
                    mid_rate=_opt_decimal(row.get("mid_rate")),
                    ask_rate=_opt_decimal(row.get("ask_rate")),
                    source=row["source"].strip(),
                )
            )
        return build_market_snapshot(
            snapshot_id=snapshot_id,
            as_of=as_of,
            valuation_date=valuation_date,
            currency=currency,
            quotes=quotes,
            max_staleness_seconds=max_staleness_seconds,
        )
    except Exception as exc:
        if isinstance(exc, ValidationError):
            raise
        raise ValidationError(f"Failed to load CSV market snapshot: {exc}") from exc
