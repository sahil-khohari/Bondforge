import type {
  AuditSummaryResponse,
  BondAnalyticsResponse,
  BondPriceResponse,
  BondTermSheet,
  CashFlowsResponse,
  CompoundingConvention,
  CurveInput,
  CurveValidateResponse,
  DemandDataset,
  DemandElasticityResponse,
  DemandObservation,
  DemoDatasetsPayload,
  HealthResponse,
  MarketSnapshot,
  PriceQuoteType,
  YieldAnalyticsResponse,
} from "../types/api";

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");

export class ApiClientError extends Error {
  readonly status: number;
  readonly errorCode: string;
  readonly detail?: unknown;

  constructor(status: number, errorCode: string, message: string, detail?: unknown) {
    super(message);
    this.name = "ApiClientError";
    this.status = status;
    this.errorCode = errorCode;
    this.detail = detail;
  }
}

async function requestJson<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: {
      "Content-Type": "application/json",
      ...(options?.headers ?? {}),
    },
    ...options,
  });

  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const errCode = body?.error_code ?? `HTTP_${response.status}`;
    const message = body?.message ?? `Request failed with status ${response.status}`;
    throw new ApiClientError(response.status, errCode, message, body?.detail);
  }
  return body as T;
}

export const bondForgeApi = {
  getHealth(): Promise<HealthResponse> {
    return requestJson<HealthResponse>("/api/v1/health");
  },

  getAuditSummary(): Promise<AuditSummaryResponse> {
    return requestJson<AuditSummaryResponse>("/api/v1/audit/summary");
  },

  getDemoDatasets(): Promise<DemoDatasetsPayload> {
    return requestJson<DemoDatasetsPayload>("/api/v1/demo-datasets");
  },

  priceBond(payload: {
    term_sheet: BondTermSheet;
    settlement_date: string;
    pricing_method: "YTM" | "CURVE";
    ytm?: string;
    compounding: CompoundingConvention;
    curve?: CurveInput;
    credit_spread?: string;
  }): Promise<BondPriceResponse> {
    return requestJson<BondPriceResponse>("/api/v1/bonds/price", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  analyzeYields(payload: {
    term_sheet: BondTermSheet;
    settlement_date: string;
    target_price: string;
    quote_type: PriceQuoteType;
    compounding: CompoundingConvention;
  }): Promise<YieldAnalyticsResponse> {
    return requestJson<YieldAnalyticsResponse>("/api/v1/bonds/yield", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  analyzeRisk(payload: {
    term_sheet: BondTermSheet;
    settlement_date: string;
    pricing_method: "YTM" | "CURVE";
    ytm?: string;
    compounding: CompoundingConvention;
    shock_bps_list?: string[];
    curve?: CurveInput;
    curve_bump_bps?: string;
    credit_spread?: string;
  }): Promise<BondAnalyticsResponse> {
    return requestJson<BondAnalyticsResponse>("/api/v1/bonds/analytics", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  generateCashFlows(payload: { term_sheet: BondTermSheet }): Promise<CashFlowsResponse> {
    return requestJson<CashFlowsResponse>("/api/v1/bonds/cashflows", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  validateSnapshot(snapshot: MarketSnapshot, maxStalenessSeconds?: number) {
    return requestJson<{
      calculation_id: string;
      content_hash: string;
      quote_count: number;
      snapshot: MarketSnapshot;
    }>("/api/v1/market-data/snapshots", {
      method: "POST",
      body: JSON.stringify({
        snapshot,
        max_staleness_seconds: maxStalenessSeconds ?? null,
      }),
    });
  },

  validateCurve(curve: CurveInput): Promise<CurveValidateResponse> {
    return requestJson<CurveValidateResponse>("/api/v1/curves/validate", {
      method: "POST",
      body: JSON.stringify({ curve }),
    });
  },

  evaluateDemand(payload: {
    bond_id: string;
    arc_pair?: [DemandObservation, DemandObservation];
    dataset?: DemandDataset | null;
    min_observations?: number;
    confidence_level?: number;
    run_holdout_validation?: boolean;
  }): Promise<DemandElasticityResponse> {
    return requestJson<DemandElasticityResponse>("/api/v1/demand/elasticity", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
};
