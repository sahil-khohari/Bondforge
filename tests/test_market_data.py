"""Tests for market data models, validation, staleness, ingestion, and snapshot reproducibility."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json

import pytest
from pydantic import ValidationError as PydanticValidationError

from bondforge.exceptions import ValidationError
from bondforge.market_data import (
    InstrumentType,
    MarketQuote,
    QuoteConvention,
    build_market_snapshot,
    load_market_snapshot_csv,
    load_market_snapshot_json,
    validate_snapshot_freshness,
)


def _ts(hour: int = 10, minute: int = 0) -> datetime:
    return datetime(2026, 1, 15, hour, minute, tzinfo=timezone.utc)


def _quote(
    instrument_id: str = "INR-DEPO-6M",
    *,
    tenor_label: str | None = "6M",
    maturity_date: date | None = None,
    quote_convention: QuoteConvention = QuoteConvention.ZERO_RATE,
    bid: str | None = "0.0640",
    mid: str | None = "0.0645",
    ask: str | None = "0.0650",
    observed_at: datetime | None = None,
    currency: str = "INR",
) -> MarketQuote:
    return MarketQuote(
        instrument_id=instrument_id,
        instrument_type=InstrumentType.ZERO_BOND,
        currency=currency,
        observation_date=date(2026, 1, 15),
        observed_at=observed_at or _ts(9, 55),
        maturity_date=maturity_date,
        tenor_label=tenor_label,
        quote_convention=quote_convention,
        bid_rate=Decimal(bid) if bid is not None else None,
        mid_rate=Decimal(mid) if mid is not None else None,
        ask_rate=Decimal(ask) if ask is not None else None,
        source="FBIL_MOCK",
    )


def test_valid_quotes_and_effective_midpoint() -> None:
    q_mid = _quote("Q1")
    assert q_mid.effective_mid == Decimal("0.0645")
    assert q_mid.maturity_date == date(2026, 7, 15)

    q_bid_ask = _quote("Q2", bid="0.0600", mid=None, ask="0.0620")
    assert q_bid_ask.effective_mid == Decimal("0.0610")


def test_invalid_bid_mid_ask_missing_and_nonfinite_rejected() -> None:
    # bid > ask
    with pytest.raises(PydanticValidationError):
        _quote("BAD-SPREAD", bid="0.0700", mid=None, ask="0.0650")

    # mid < bid
    with pytest.raises(PydanticValidationError):
        _quote("BAD-MID-LOW", bid="0.0650", mid="0.0640", ask="0.0660")

    # mid > ask
    with pytest.raises(PydanticValidationError):
        _quote("BAD-MID-HIGH", bid="0.0640", mid="0.0670", ask="0.0660")

    # Missing observation (neither mid nor full bid/ask)
    with pytest.raises(PydanticValidationError):
        _quote("MISSING-OBS", bid="0.0640", mid=None, ask=None)

    # Non-finite quote
    with pytest.raises(PydanticValidationError):
        _quote("NAN-RATE", bid=None, mid="NaN", ask=None)

    # Invalid discount factor <= 0
    with pytest.raises(PydanticValidationError):
        _quote(
            "ZERO-DF",
            quote_convention=QuoteConvention.DISCOUNT_FACTOR,
            bid=None,
            mid="0",
            ask=None,
        )


def test_duplicate_instruments_currency_mismatch_and_staleness() -> None:
    q1 = _quote("INR-1Y", tenor_label="1Y", observed_at=_ts(9, 50))
    q1_dup = _quote("INR-1Y", tenor_label="2Y", observed_at=_ts(9, 51))
    with pytest.raises(ValidationError):
        build_market_snapshot(
            snapshot_id="DUP",
            as_of=_ts(10, 0),
            valuation_date=date(2026, 1, 15),
            currency="INR",
            quotes=[q1, q1_dup],
        )

    # Stale quote rejected by snapshot max_staleness_seconds
    stale_q = _quote("INR-STALE", tenor_label="1Y", observed_at=_ts(8, 0))
    with pytest.raises(ValidationError):
        build_market_snapshot(
            snapshot_id="STALE",
            as_of=_ts(10, 0),
            valuation_date=date(2026, 1, 15),
            currency="INR",
            quotes=[stale_q],
            max_staleness_seconds=1800,
        )

    # Future quote timestamp > as_of rejected
    future_q = _quote("INR-FUTURE", tenor_label="1Y", observed_at=_ts(10, 5))
    with pytest.raises(ValidationError):
        build_market_snapshot(
            snapshot_id="FUTURE",
            as_of=_ts(10, 0),
            valuation_date=date(2026, 1, 15),
            currency="INR",
            quotes=[future_q],
        )

    # Explicit freshness validation helper
    snap = build_market_snapshot(
        snapshot_id="FRESH",
        as_of=_ts(10, 0),
        valuation_date=date(2026, 1, 15),
        currency="INR",
        quotes=[_quote("INR-1Y", tenor_label="1Y", observed_at=_ts(9, 45))],
    )
    validate_snapshot_freshness(snap, timedelta(minutes=20))
    with pytest.raises(ValidationError):
        validate_snapshot_freshness(snap, timedelta(minutes=5))


def test_json_and_csv_ingestion_and_snapshot_reproducibility() -> None:
    csv_data = (
        "instrument_id,instrument_type,currency,observation_date,observed_at,maturity_date,"
        "tenor_days,tenor_label,quote_convention,bid_rate,mid_rate,ask_rate,source\n"
        "INR-1Y,ZERO_BOND,INR,2026-01-15,2026-01-15T09:55:00+00:00,2027-01-15,,1Y,ZERO_RATE,0.0640,0.0645,0.0650,FBIL\n"
        "INR-6M,ZERO_BOND,INR,2026-01-15,2026-01-15T09:55:00+00:00,2026-07-15,,6M,ZERO_RATE,0.0620,0.0625,0.0630,FBIL\n"
    )
    snap_csv_a = load_market_snapshot_csv(
        csv_data,
        snapshot_id="SNAP-1",
        as_of=_ts(10, 0),
        valuation_date=date(2026, 1, 15),
        currency="INR",
    )
    snap_csv_b = load_market_snapshot_csv(
        csv_data,
        snapshot_id="SNAP-1",
        as_of=_ts(10, 0),
        valuation_date=date(2026, 1, 15),
        currency="INR",
    )
    assert snap_csv_a == snap_csv_b
    assert snap_csv_a.content_hash == snap_csv_b.content_hash

    json_payload = json.dumps(snap_csv_a.model_dump(mode="json"))
    snap_json = load_market_snapshot_json(json_payload)
    assert snap_json == snap_csv_a
    assert snap_json.content_hash == snap_csv_a.content_hash

    # Missing quote cell in CSV fails loudly
    bad_csv = (
        "instrument_id,instrument_type,currency,observation_date,observed_at,maturity_date,"
        "tenor_days,tenor_label,quote_convention,bid_rate,mid_rate,ask_rate,source\n"
        "INR-6M,ZERO_BOND,INR,2026-01-15,2026-01-15T09:55:00+00:00,2026-07-15,,6M,ZERO_RATE,,,,FBIL\n"
    )
    with pytest.raises(ValidationError):
        load_market_snapshot_csv(
            bad_csv,
            snapshot_id="BAD",
            as_of=_ts(10, 0),
            valuation_date=date(2026, 1, 15),
            currency="INR",
        )
