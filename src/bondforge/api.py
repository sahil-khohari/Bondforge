"""FastAPI application for BONDForge with versioned routes, CORS, OpenAPI, and safe exception mapping."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError as PydanticValidationError

from bondforge.api_models import (
    APIErrorResponse,
    AuditSummaryResponse,
    BatchBondPriceRequest,
    BatchBondPriceResponse,
    BondAnalyticsRequest,
    BondAnalyticsResponse,
    BondPriceRequest,
    BondPriceResponse,
    CashFlowsRequest,
    CashFlowsResponse,
    CurvePriceRequest,
    CurveValidateRequest,
    CurveValidateResponse,
    DemandElasticityRequest,
    DemandElasticityResponse,
    HealthResponse,
    MarketSnapshotResponse,
    MarketSnapshotValidateRequest,
    YieldAnalyticsRequest,
    YieldAnalyticsResponse,
)
from bondforge.api_services import BondForgeService
from bondforge.config import AppSettings
from bondforge.exceptions import (
    BondForgeError,
    ConvergenceError,
    CurveArbitrageError,
    ValidationError,
)


def create_app(settings: AppSettings | None = None) -> FastAPI:
    """Create and configure the BONDForge FastAPI application."""
    cfg = settings or AppSettings.from_env()
    service = BondForgeService(cfg)

    app = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        description="Deterministic High-Precision Bond Pricing, Yield Curve, Risk, and Demand Elasticity API.",
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )
    app.state.service = service

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization"],
    )

    @app.exception_handler(ValidationError)
    async def _handle_domain_validation(_: Request, exc: ValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=APIErrorResponse(
                error_code="VALIDATION_ERROR",
                message=str(exc),
            ).model_dump(mode="json"),
        )

    @app.exception_handler(CurveArbitrageError)
    async def _handle_curve_arbitrage(_: Request, exc: CurveArbitrageError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=APIErrorResponse(
                error_code="CURVE_ARBITRAGE_ERROR",
                message=str(exc),
            ).model_dump(mode="json"),
        )

    @app.exception_handler(ConvergenceError)
    async def _handle_convergence(_: Request, exc: ConvergenceError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=APIErrorResponse(
                error_code="CONVERGENCE_ERROR",
                message=str(exc),
            ).model_dump(mode="json"),
        )

    def _sanitize_errors(errors: Sequence[Any]) -> list[dict[str, Any]]:
        return [
            {
                "loc": [str(part) for part in err.get("loc", ())],
                "msg": str(err.get("msg", "Invalid value")),
                "type": str(err.get("type", "value_error")),
            }
            for err in errors
        ]

    @app.exception_handler(RequestValidationError)
    async def _handle_request_validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=APIErrorResponse(
                error_code="REQUEST_VALIDATION_ERROR",
                message="Input payload failed schema validation",
                detail=_sanitize_errors(exc.errors()),
            ).model_dump(mode="json"),
        )

    @app.exception_handler(PydanticValidationError)
    async def _handle_pydantic_validation(_: Request, exc: PydanticValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=APIErrorResponse(
                error_code="SCHEMA_VALIDATION_ERROR",
                message="Domain schema validation failed",
                detail=_sanitize_errors(exc.errors()),
            ).model_dump(mode="json"),
        )

    @app.exception_handler(BondForgeError)
    async def _handle_bondforge_error(_: Request, exc: BondForgeError) -> JSONResponse:
        return JSONResponse(
            status_code=400,
            content=APIErrorResponse(
                error_code="ENGINE_ERROR",
                message=str(exc),
            ).model_dump(mode="json"),
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected(_: Request, __: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=500,
            content=APIErrorResponse(
                error_code="INTERNAL_ERROR",
                message="An internal processing error occurred",
            ).model_dump(mode="json"),
        )

    prefix = cfg.api_prefix

    @app.get(f"{prefix}/health", response_model=HealthResponse, tags=["System"])
    def health() -> HealthResponse:
        return service.health()

    @app.get(f"{prefix}/audit/summary", response_model=AuditSummaryResponse, tags=["Audit"])
    def audit_summary() -> AuditSummaryResponse:
        return service.audit.summary()

    @app.get(f"{prefix}/demo-datasets", tags=["Demo"])
    def demo_datasets() -> dict:
        return service.load_demo_datasets()

    @app.post(f"{prefix}/bonds/price", response_model=BondPriceResponse, tags=["Bonds"])
    def price_bond(req: BondPriceRequest) -> BondPriceResponse:
        return service.price_bond(req)

    @app.post(f"{prefix}/bonds/price/batch", response_model=BatchBondPriceResponse, tags=["Bonds"])
    def price_bonds_batch(req: BatchBondPriceRequest) -> BatchBondPriceResponse:
        return service.price_bonds_batch(req)

    @app.post(f"{prefix}/bonds/yield", response_model=YieldAnalyticsResponse, tags=["Bonds"])
    def bond_yield(req: YieldAnalyticsRequest) -> YieldAnalyticsResponse:
        return service.analyze_yields(req)

    @app.post(f"{prefix}/bonds/analytics", response_model=BondAnalyticsResponse, tags=["Bonds"])
    def bond_analytics(req: BondAnalyticsRequest) -> BondAnalyticsResponse:
        return service.analyze_risk(req)

    @app.post(f"{prefix}/bonds/cashflows", response_model=CashFlowsResponse, tags=["Bonds"])
    def bond_cashflows(req: CashFlowsRequest) -> CashFlowsResponse:
        return service.generate_cashflows(req)

    @app.post(
        f"{prefix}/market-data/snapshots",
        response_model=MarketSnapshotResponse,
        tags=["Market Data"],
    )
    def validate_snapshot(req: MarketSnapshotValidateRequest) -> MarketSnapshotResponse:
        return service.validate_market_snapshot(req)

    @app.post(f"{prefix}/curves/validate", response_model=CurveValidateResponse, tags=["Curves"])
    def validate_curve(req: CurveValidateRequest) -> CurveValidateResponse:
        return service.validate_curve(req)

    @app.post(f"{prefix}/curves/price", response_model=BondPriceResponse, tags=["Curves"])
    def price_curve(req: CurvePriceRequest) -> BondPriceResponse:
        return service.price_with_curve(req)

    @app.post(
        f"{prefix}/demand/elasticity",
        response_model=DemandElasticityResponse,
        tags=["Demand"],
    )
    def demand_elasticity(req: DemandElasticityRequest) -> DemandElasticityResponse:
        return service.evaluate_demand(req)

    @app.get(f"{prefix}/{{unknown_path:path}}", include_in_schema=False)
    def api_not_found(unknown_path: str) -> JSONResponse:
        return JSONResponse(
            status_code=404,
            content=APIErrorResponse(
                error_code="NOT_FOUND",
                message=f"API endpoint '{prefix}/{unknown_path}' not found",
            ).model_dump(mode="json"),
        )

    # Production React static bundle serving (when frontend/dist exists)
    dist_dir = cfg.frontend_dist_dir
    if dist_dir is not None and dist_dir.is_dir():
        resolved_dist = dist_dir.resolve()
        assets_dir = resolved_dist / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

        index_file = resolved_dist / "index.html"

        @app.get("/", include_in_schema=False)
        def serve_root() -> FileResponse:
            if not index_file.is_file():
                raise HTTPException(status_code=404, detail="Frontend index.html not found")
            return FileResponse(index_file)

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str) -> Any:
            if full_path.startswith("api/") or full_path in ("api", "docs", "redoc", "openapi.json"):
                return JSONResponse(
                    status_code=404,
                    content=APIErrorResponse(
                        error_code="NOT_FOUND",
                        message=f"Resource '/{full_path}' not found",
                    ).model_dump(mode="json"),
                )
            candidate = (resolved_dist / full_path).resolve()
            if candidate.is_relative_to(resolved_dist) and candidate.is_file():
                return FileResponse(candidate)
            if index_file.is_file():
                return FileResponse(index_file)
            return JSONResponse(
                status_code=404,
                content=APIErrorResponse(
                    error_code="NOT_FOUND",
                    message="Frontend distribution not found",
                ).model_dump(mode="json"),
            )

    return app


app = create_app()
