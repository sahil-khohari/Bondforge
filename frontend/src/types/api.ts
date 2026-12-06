export type DayCountConvention =
  | "ACT/365F"
  | "ACT/360"
  | "ACT/ACT_ISDA"
  | "ACT/ACT_ICMA"
  | "30/360_US"
  | "30E/360"
  | "30E/360_ISDA";

export type CouponFrequency = 0 | 1 | 2 | 4 | 12;
export type CouponType = "FIXED" | "ZERO_COUPON" | "STEP_UP" | "FLOATING";
export type CompoundingConvention = "PERIODIC" | "CONTINUOUS";
export type BusinessDayConvention =
  | "UNADJUSTED"
  | "FOLLOWING"
  | "MODIFIED_FOLLOWING"
  | "PRECEDING";
export type StubRule = "BACKWARD" | "FORWARD";
export type PriceQuoteType = "CLEAN" | "DIRTY";

export interface StepUpCoupon {
  effective_date: string;
  coupon_rate: string;
}

export interface AmortizationEntry {
  payment_date: string;
  principal_amount: string;
}

export interface OptionEvent {
  exercise_date: string;
  exercise_price: string;
  option_type: "CALL" | "PUT";
}

export interface BondTermSheet {
  bond_id: string;
  face_value: string;
  currency: string;
  issue_date: string;
  maturity_date: string;
  first_coupon_date?: string | null;
  penultimate_coupon_date?: string | null;
  coupon_type: CouponType;
  coupon_rate: string;
  frequency: CouponFrequency;
  day_count: DayCountConvention;
  business_day_convention: BusinessDayConvention;
  calendar_id: string;
  end_of_month: boolean;
  stub_rule: StubRule;
  ex_dividend_days: number;
  adjust_accrual_dates: boolean;
  spread?: string;
  floating_index?: string;
  fixing_lag_days?: number;
  floating_index_rate?: string | null;
  floor_rate?: string | null;
  cap_rate?: string | null;
  step_schedule?: StepUpCoupon[];
  amortization_schedule?: AmortizationEntry[];
  call_put_schedule?: OptionEvent[];
}

export interface AuditRecord {
  calculation_id: string;
  instrument_id: string;
  timestamp: string;
  pricing_method: string;
  snapshot_reference: string | null;
  metadata: Record<string, string>;
}

export interface AuditSummaryResponse {
  total_calculations: number;
  recent_records: AuditRecord[];
}

export interface HealthResponse {
  status: "ok";
  version: string;
  engine_available: boolean;
  modules: string[];
}

export interface MarketQuote {
  instrument_id: string;
  instrument_type: string;
  currency: string;
  observation_date: string;
  observed_at: string;
  maturity_date?: string | null;
  tenor_days?: number | null;
  tenor_label?: string | null;
  quote_convention: string;
  bid_rate?: string | null;
  mid_rate?: string | null;
  ask_rate?: string | null;
  source: string;
}

export interface MarketSnapshot {
  snapshot_id: string;
  as_of: string;
  valuation_date: string;
  currency: string;
  quotes: MarketQuote[];
  max_staleness_seconds?: number | null;
}

export interface CurveConstructionConfig {
  curve_id: string;
  currency: string;
  valuation_date: string;
  day_count: DayCountConvention;
  compounding: CompoundingConvention;
  compounding_frequency?: number | null;
  interpolation: "LINEAR_ZERO" | "LOG_LINEAR_DF";
  extrapolation: "NONE" | "FLAT_FORWARD";
  allow_negative_rates: boolean;
  enforce_monotone_discount: boolean;
}

export interface CurveNodeInput {
  maturity_date: string;
  value: string;
  source_instrument_id?: string | null;
}

export interface CurveInput {
  config: CurveConstructionConfig;
  zero_nodes?: CurveNodeInput[];
  df_nodes?: CurveNodeInput[];
  snapshot?: MarketSnapshot | null;
}

export interface BondPriceResponse {
  calculation_id: string;
  timestamp: string;
  bond_id: string;
  currency: string;
  settlement_date: string;
  pricing_method: "YTM" | "CURVE";
  dirty_price: string;
  clean_price: string;
  accrued_interest: string;
  ytm: string | null;
  compounding: CompoundingConvention;
  day_count: DayCountConvention;
  precision_mode: string;
  remaining_cashflows: number;
  is_ex_dividend: boolean;
  provenance: Record<string, string>;
  audit_record: AuditRecord;
}

export interface YieldExerciseDetail {
  option_type: "CALL" | "PUT" | "MATURITY";
  exercise_date: string;
  redemption_price: string;
  yield_value: string;
  dirty_price: string;
  clean_price: string;
}

export interface YieldAnalyticsResponse {
  calculation_id: string;
  timestamp: string;
  result: {
    bond_id: string;
    valuation_date: string;
    settlement_date: string;
    methodology: string;
    ytm: string;
    ytc: string | null;
    ytp: string | null;
    ytw: string | null;
    worst_event_type: "CALL" | "PUT" | "MATURITY";
    worst_exercise_date: string | null;
    exercise_yields: YieldExerciseDetail[];
    assumptions: Record<string, string>;
  };
  audit_record: AuditRecord;
}

export interface CashFlowItem {
  accrual_start: string;
  accrual_end: string;
  payment_date: string;
  unadjusted_payment_date: string | null;
  reference_start: string | null;
  reference_end: string | null;
  accrual_year_fraction: string | null;
  coupon_rate: string;
  coupon_amount: string;
  principal_amount: string;
  total_amount: string;
  remaining_principal: string;
  is_stub: boolean;
  ex_dividend_date: string | null;
}

export interface CashFlowsResponse {
  calculation_id: string;
  timestamp: string;
  schedule: {
    bond_id: string;
    cashflows: CashFlowItem[];
    option_events: Array<{
      option_type: "CALL" | "PUT";
      unadjusted_exercise_date: string;
      adjusted_exercise_date: string;
      exercise_price: string;
    }>;
    calendar_id: string;
    stub_rule: StubRule;
    day_count: DayCountConvention;
    provenance: Record<string, string>;
  };
  total_coupon: string;
  total_principal: string;
  audit_record: AuditRecord;
}

export interface CurveNode {
  maturity_date: string;
  year_fraction: string;
  zero_rate: string;
  discount_factor: string;
  source_instrument_id: string | null;
}

export interface ForwardSegment {
  start_date: string;
  end_date: string;
  simple_forward: string;
  periodic_annual_forward: string;
  continuous_forward: string;
}

export interface CurveValidateResponse {
  calculation_id: string;
  timestamp: string;
  metadata: {
    curve_id: string;
    currency: string;
    valuation_date: string;
    day_count: DayCountConvention;
    compounding: CompoundingConvention;
    compounding_frequency: number | null;
    interpolation: string;
    extrapolation: string;
    snapshot_id: string | null;
  };
  nodes: CurveNode[];
  forward_segments: ForwardSegment[];
  audit_record: AuditRecord;
}

export interface YieldShockScenario {
  shock_bps: string;
  shocked_yield: string;
  base_dirty_price: string;
  shocked_dirty_price: string;
  shocked_clean_price: string;
  exact_price_change: string;
  exact_pct_change: string;
  duration_approx_change: string;
  duration_convexity_approx_change: string;
  duration_approx_error: string;
  duration_convexity_approx_error: string;
}

export interface BondAnalyticsResponse {
  calculation_id: string;
  timestamp: string;
  bond_id: string;
  currency: string;
  pricing_method: "YTM" | "CURVE";
  duration: {
    dirty_price: string;
    macaulay_duration: string;
    modified_duration: string;
    assumptions: Record<string, string>;
  } | null;
  convexity: {
    dirty_price: string;
    convexity: string;
  } | null;
  risk_measures: {
    quote_unit: string;
    dv01_analytic: string;
    dv01_central_bump: string;
    pv01: string;
    bump_size_bps: string;
  } | null;
  sensitivity: {
    base_yield: string;
    base_dirty_price: string;
    scenarios: YieldShockScenario[];
  } | null;
  curve_effective_risk: {
    base_dirty_price: string;
    base_clean_price: string;
    bumped_down_price: string;
    bumped_up_price: string;
    bump_bps: string;
    effective_duration: string;
    effective_convexity: string;
    dv01: string;
    pv01: string;
  } | null;
  audit_record: AuditRecord;
}

export interface DemandObservation {
  price: string;
  quantity: string;
  observed_at?: string | null;
  unit_price: string;
  unit_quantity: string;
}

export interface DemandDataset {
  dataset_id: string;
  bond_id: string;
  source: string;
  observation_period: string;
  is_synthetic: boolean;
  observations: DemandObservation[];
}

export interface DemandElasticityResponse {
  calculation_id: string;
  timestamp: string;
  availability: {
    bond_id: string;
    elasticity_available: boolean;
    reason: string;
  };
  arc_result: {
    bond_id: string;
    p1: string;
    q1: string;
    p2: string;
    q2: string;
    pct_quantity_change: string;
    pct_price_change: string;
    arc_elasticity: string;
    interpretation: string;
  } | null;
  log_log_result: {
    dataset_id: string;
    bond_id: string;
    source: string;
    observation_period: string;
    is_synthetic: boolean;
    price_unit: string;
    quantity_unit: string;
    n_observations: number;
    alpha: number;
    elasticity_beta: number;
    standard_error: number;
    confidence_level: number;
    confidence_interval: [number, number];
    diagnostics: {
      r_squared: number;
      adjusted_r_squared: number;
      residual_std_error: number;
      t_statistic: number | null;
      p_value: number;
      mean_residual: number;
      max_abs_residual: number;
      residuals: number[];
    };
    causal_disclaimer: string;
  } | null;
  validation_result: {
    train_size: number;
    test_size: number;
    estimated_elasticity: number;
    in_sample_r_squared: number;
    out_of_sample_rmse_log_q: number;
    out_of_sample_mape_q: number;
    predicted_quantities: number[];
    actual_quantities: number[];
    out_of_sample_residuals: number[];
  } | null;
  audit_record: AuditRecord;
}

export interface DemoDatasetsPayload {
  bonds?: Array<{
    label: string;
    settlement_date: string;
    default_ytm: string;
    term_sheet: BondTermSheet;
  }>;
  market_snapshot?: MarketSnapshot;
  synthetic_demand?: DemandDataset;
}
