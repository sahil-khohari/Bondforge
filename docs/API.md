# BONDForge — REST API Specification (`/api/v1`)

**Backend Entrypoint:** `bondforge.api:app`  
**OpenAPI / Swagger UI:** `GET /docs` and `GET /openapi.json`  
**Phase:** Phase 5 — Backend API & Frontend Integration

---

## 1. Configuration (`BONDFORGE_*` Environment Variables)

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `BONDFORGE_CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000,http://127.0.0.1:8000` | Comma-separated allowed CORS origins |
| `BONDFORGE_MAX_CURVE_NODES` | `250` | Maximum nodes/quotes accepted per curve request |
| `BONDFORGE_MAX_SHOCK_SCENARIOS` | `100` | Maximum yield-shock scenarios per analytics request |
| `BONDFORGE_MAX_DEMAND_OBS` | `5000` | Maximum demand observations per elasticity request |
| `BONDFORGE_MAX_AUDIT_RECORDS` | `500` | Bounded in-memory audit history size |
| `BONDFORGE_AUDIT_LOG_PATH` | *(unset)* | Optional JSONL file path to persist audit records |
| `BONDFORGE_DATA_DIR` | `./data` | Directory containing explicitly labelled demo JSON fixtures |

---

## 2. Endpoints

| Method | Path | Purpose |
| :--- | :--- | :--- |
| `GET` | `/api/v1/health` | Service status, version, and engine module availability |
| `GET` | `/api/v1/audit/summary` | Total calculation counter and recent `AuditRecord` entries |
| `GET` | `/api/v1/demo-datasets` | Explicitly labelled demo bonds, snapshot, and synthetic demand fixtures |
| `POST` | `/api/v1/bonds/price` | Price a bond using flat `YTM` or a validated `CURVE` |
| `POST` | `/api/v1/bonds/yield` | Solve `YTM`, plus contractual `YTC`, `YTP`, `YTW` where unambiguous |
| `POST` | `/api/v1/bonds/analytics` | Compute Duration, Convexity, DV01/PV01, Sensitivity Matrix, or Curve Effective Risk |
| `POST` | `/api/v1/bonds/cashflows` | Generate full contractual schedule with unadjusted/adjusted payment dates |
| `POST` | `/api/v1/market-data/snapshots` | Validate a `MarketSnapshot` (bid/mid/ask, duplicates, staleness, SHA-256 hash) |
| `POST` | `/api/v1/curves/validate` | Construct/validate a `YieldCurve` and compute adjacent-node forward segments |
| `POST` | `/api/v1/curves/price` | Dedicated curve-based bond pricing endpoint |
| `POST` | `/api/v1/demand/elasticity` | Evaluate Arc Elasticity, Log-Log OLS Regression, Holdout Validation, or explicit unavailability |

---

## 3. Sample Requests & Responses

### `POST /api/v1/bonds/price` (Flat-YTM Mode)
```json
{
  "term_sheet": {
    "bond_id": "YUBI-CORP-2031-8PCT",
    "face_value": "100",
    "currency": "INR",
    "issue_date": "2026-01-15",
    "maturity_date": "2031-01-15",
    "coupon_type": "FIXED",
    "coupon_rate": "0.08",
    "frequency": 2,
    "day_count": "30/360_US"
  },
  "settlement_date": "2026-04-15",
  "pricing_method": "YTM",
  "ytm": "0.0785",
  "compounding": "PERIODIC"
}
```

### Error Payload (`422 Unprocessable Entity`)
Domain validation, convergence, and curve arbitrage failures map cleanly without stack-trace leakage:
```json
{
  "error_code": "VALIDATION_ERROR",
  "message": "pricing_method='YTM' requires explicit 'ytm' input",
  "detail": null
}
```
