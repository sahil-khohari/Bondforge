"""Environment-based configuration for the BONDForge API and dashboard."""

from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel, ConfigDict


def _parse_cors_origins(raw: str | None) -> tuple[str, ...]:
    if not raw or not raw.strip():
        return (
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
        )
    return tuple(item.strip() for item in raw.split(",") if item.strip())


class AppSettings(BaseModel):
    """Immutable runtime settings loaded from environment variables (no hardcoded secrets)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    app_name: str = "BONDForge API"
    app_version: str = "0.1.0"
    api_prefix: str = "/api/v1"
    cors_origins: tuple[str, ...]
    max_curve_nodes: int = 250
    max_shock_scenarios: int = 100
    max_demand_observations: int = 5000
    max_batch_size: int = 1000
    max_audit_records: int = 500
    audit_log_path: Path | None = None
    data_dir: Path
    frontend_dist_dir: Path | None = None

    @classmethod
    def from_env(cls) -> AppSettings:
        """Load configuration from `BONDFORGE_*` environment variables."""
        audit_raw = os.environ.get("BONDFORGE_AUDIT_LOG_PATH", "").strip()
        data_raw = os.environ.get("BONDFORGE_DATA_DIR", "").strip()
        dist_raw = os.environ.get("BONDFORGE_FRONTEND_DIST", "").strip()
        repo_root = Path(__file__).resolve().parents[2]
        default_data = repo_root / "data"
        default_dist = repo_root / "frontend" / "dist"
        resolved_dist = Path(dist_raw) if dist_raw else (default_dist if default_dist.is_dir() else None)
        return cls(
            cors_origins=_parse_cors_origins(os.environ.get("BONDFORGE_CORS_ORIGINS")),
            max_curve_nodes=int(os.environ.get("BONDFORGE_MAX_CURVE_NODES", "250")),
            max_shock_scenarios=int(os.environ.get("BONDFORGE_MAX_SHOCK_SCENARIOS", "100")),
            max_demand_observations=int(os.environ.get("BONDFORGE_MAX_DEMAND_OBS", "5000")),
            max_batch_size=int(os.environ.get("BONDFORGE_MAX_BATCH_SIZE", "1000")),
            max_audit_records=int(os.environ.get("BONDFORGE_MAX_AUDIT_RECORDS", "500")),
            audit_log_path=Path(audit_raw) if audit_raw else None,
            data_dir=Path(data_raw) if data_raw else default_data,
            frontend_dist_dir=resolved_dist,
        )
