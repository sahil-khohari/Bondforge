# BONDForge — Market Data Schema & Snapshot Validation

**Module:** `src/bondforge/market_data.py`  
**Phase:** Phase 3 — Part A

---

## 1. Domain Models

### `MarketQuote` (Immutable Pydantic v2 Model)
Represents a single point-in-time market quote observation:
- `instrument_id`: Unique string identifier within a snapshot.
- `instrument_type`: `DEPOSIT`, `TREASURY_BILL`, `ZERO_BOND`, `GOVT_BOND`, `CORPORATE_BOND`, `SWAP`, `OIS`, `CREDIT_SPREAD`.
- `currency`: 3-letter ISO currency code (normalized uppercase).
- `observation_date`, `observed_at`: Observation calendar date and timestamp.
- `maturity_date` / `tenor_days` / `tenor_label`: Resolves explicit maturity date (validated `maturity_date > observation_date`, consistent if multiple provided).
- `quote_convention`: `ZERO_RATE`, `DISCOUNT_FACTOR`, `DEPOSIT_RATE`, `PAR_YIELD`, `SPREAD_BPS`.
- `bid_rate`, `mid_rate`, `ask_rate`: Exact `Decimal` rates (never floats).
- `source`: Provenance string (e.g., `"FBIL"`, `"CCIL"`, `"BLOOMBERG_SNAPSHOT"`).

### `MarketSnapshot` (Immutable Point-in-Time Bundle)
- `snapshot_id`, `as_of`, `valuation_date`, `currency`, `quotes`, optional `max_staleness_seconds`.
- Exposes `content_hash` (deterministic SHA-256 fingerprint over canonical JSON).

---

## 2. Strict Validation Guarantees

1. **No Missing Observation Fabrication:** Requires either `mid_rate` or *both* `bid_rate` and `ask_rate` (`effective_mid` = `(bid + ask) / 2`). Missing quotes fail loudly.
2. **Bid/Mid/Ask Ordering:** Enforces `bid_rate <= ask_rate`, and when `mid_rate` is supplied, `bid_rate <= mid_rate <= ask_rate`.
3. **Finite & Domain Checks:** Rejects `NaN`/`Inf` rates and non-positive `DISCOUNT_FACTOR` quotes (`<= 0`).
4. **Duplicate & Currency Checks:** Rejects duplicate `instrument_id`s and cross-currency quotes inside a `MarketSnapshot`.
5. **Stale Data & Future-Leakage Guards:** Rejects `quote.observed_at > snapshot.as_of` and enforces `max_staleness_seconds` / `validate_snapshot_freshness(snapshot, max_staleness)`.

---

## 3. Offline Ingestion (`JSON` & `CSV`)

- `load_market_snapshot_json(source: Path | str) -> MarketSnapshot`
- `load_market_snapshot_csv(source: Path | str, *, snapshot_id, as_of, valuation_date, currency, max_staleness_seconds=None) -> MarketSnapshot`
- Both sort quotes deterministically by `(maturity_date, instrument_id)` so identical datasets yield identical `content_hash` values.
- **Limitation:** External live market feeds (REST/WebSocket/FIX) are intentionally excluded; ingestion operates strictly on local/offline snapshots.
