import React, { useEffect, useId, useState } from "react";
import { ApiClientError, bondForgeApi } from "./api/client";
import { DataChart } from "./components/DataChart";
import type {
  AuditSummaryResponse,
  BondAnalyticsResponse,
  BondPriceResponse,
  BondTermSheet,
  CashFlowsResponse,
  CompoundingConvention,
  CouponFrequency,
  CurveInput,
  CurveValidateResponse,
  DayCountConvention,
  DemandDataset,
  DemandElasticityResponse,
  DemoDatasetsPayload,
  HealthResponse,
  MarketSnapshot,
  PriceQuoteType,
  YieldAnalyticsResponse,
} from "./types/api";

type TabId =
  | "overview"
  | "pricing"
  | "cashflows"
  | "curve"
  | "risk"
  | "demand";

const DEFAULT_TERM_SHEET: BondTermSheet = {
  bond_id: "YUBI-CORP-2031-8PCT",
  face_value: "100",
  currency: "INR",
  issue_date: "2026-01-15",
  maturity_date: "2031-01-15",
  coupon_type: "FIXED",
  coupon_rate: "0.08",
  frequency: 2,
  day_count: "30/360_US",
  business_day_convention: "MODIFIED_FOLLOWING",
  calendar_id: "WEEKENDS",
  end_of_month: true,
  stub_rule: "BACKWARD",
  ex_dividend_days: 0,
  adjust_accrual_dates: false,
};

function formatExact(val: string | number | null | undefined): string {
  if (val === null || val === undefined || val === "") {
    return "Unavailable";
  }
  return String(val);
}

export function App() {
  const [activeTab, setActiveTab] = useState<TabId>("overview");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [audit, setAudit] = useState<AuditSummaryResponse | null>(null);
  const [demoData, setDemoData] = useState<DemoDatasetsPayload | null>(null);

  // Bond & Pricing inputs
  const [termSheet, setTermSheet] = useState<BondTermSheet>(DEFAULT_TERM_SHEET);
  const [settlementDate, setSettlementDate] = useState<string>("2026-04-15");
  const [pricingMethod, setPricingMethod] = useState<"YTM" | "CURVE">("YTM");
  const [ytmInput, setYtmInput] = useState<string>("0.0785");
  const [compounding, setCompounding] = useState<CompoundingConvention>("PERIODIC");
  const [creditSpread, setCreditSpread] = useState<string>("0");

  // Yield solver inputs
  const [targetPrice, setTargetPrice] = useState<string>("100.50");
  const [quoteType, setQuoteType] = useState<PriceQuoteType>("CLEAN");

  // Market snapshot & curve state
  const [snapshot, setSnapshot] = useState<MarketSnapshot | null>(null);
  const [snapshotHash, setSnapshotHash] = useState<string | null>(null);
  const [curveInterp, setCurveInterp] = useState<"LINEAR_ZERO" | "LOG_LINEAR_DF">("LOG_LINEAR_DF");
  const [curveExtrap, setCurveExtrap] = useState<"NONE" | "FLAT_FORWARD">("FLAT_FORWARD");

  // Demand inputs (empty by default -> explicit unavailable state)
  const [demandDataset, setDemandDataset] = useState<DemandDataset | null>(null);
  const [arcP1, setArcP1] = useState<string>("100.00");
  const [arcQ1, setArcQ1] = useState<string>("998.0");
  const [arcP2, setArcP2] = useState<string>("105.00");
  const [arcQ2, setArcQ2] = useState<string>("872.0");

  // Backend calculation responses
  const [priceResult, setPriceResult] = useState<BondPriceResponse | null>(null);
  const [yieldResult, setYieldResult] = useState<YieldAnalyticsResponse | null>(null);
  const [cashFlowsResult, setCashFlowsResult] = useState<CashFlowsResponse | null>(null);
  const [curveResult, setCurveResult] = useState<CurveValidateResponse | null>(null);
  const [riskResult, setRiskResult] = useState<BondAnalyticsResponse | null>(null);
  const [demandResult, setDemandResult] = useState<DemandElasticityResponse | null>(null);

  const [loadingAction, setLoadingAction] = useState<string | null>(null);
  const [errorBanner, setErrorBanner] = useState<{ code: string; message: string } | null>(null);
  const [touchedFields, setTouchedFields] = useState<Record<string, boolean>>({});
  const formHeadingId = useId();

  const buildCurveInputFromSnapshot = (snap: MarketSnapshot): CurveInput => ({
    config: {
      curve_id: `CURVE-${snap.snapshot_id}`,
      currency: snap.currency,
      valuation_date: snap.valuation_date,
      day_count: "ACT/365F",
      compounding: "CONTINUOUS",
      interpolation: curveInterp,
      extrapolation: curveExtrap,
      allow_negative_rates: true,
      enforce_monotone_discount: false,
    },
    snapshot: snap,
  });

  const refreshAudit = async () => {
    try {
      const summary = await bondForgeApi.getAuditSummary();
      setAudit(summary);
    } catch {
      // Keep existing summary on background poll error
    }
  };

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const [h, a, demo] = await Promise.all([
          bondForgeApi.getHealth(),
          bondForgeApi.getAuditSummary(),
          bondForgeApi.getDemoDatasets(),
        ]);
        if (!active) return;
        setHealth(h);
        setAudit(a);
        setDemoData(demo);
        if (demo.market_snapshot) {
          setSnapshot(demo.market_snapshot);
        }
      } catch (err) {
        if (!active) return;
        setErrorBanner({
          code: "BACKEND_UNREACHABLE",
          message:
            err instanceof Error
              ? err.message
              : "Could not reach BONDForge FastAPI service.",
        });
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  const runWithErrorHandling = async (action: string, fn: () => Promise<void>) => {
    setLoadingAction(action);
    setErrorBanner(null);
    try {
      await fn();
      await refreshAudit();
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorBanner({ code: err.errorCode, message: err.message });
      } else {
        setErrorBanner({
          code: "CLIENT_ERROR",
          message: err instanceof Error ? err.message : "Unexpected client error",
        });
      }
    } finally {
      setLoadingAction(null);
    }
  };

  const handleCalculateAll = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!termSheet.bond_id.trim() || Number(termSheet.face_value) <= 0) {
      setTouchedFields({ bond_id: true, face_value: true });
      setErrorBanner({
        code: "INPUT_VALIDATION",
        message: "Provide a valid Bond ID and positive Face Value before submitting.",
      });
      return;
    }
    if (pricingMethod === "CURVE" && !snapshot) {
      setErrorBanner({
        code: "MISSING_CURVE",
        message: "Load or validate a Market Snapshot before running CURVE pricing.",
      });
      return;
    }

    await runWithErrorHandling("pricing", async () => {
      const curveInput = snapshot ? buildCurveInputFromSnapshot(snapshot) : undefined;
      const [pRes, cfRes, rRes] = await Promise.all([
        bondForgeApi.priceBond({
          term_sheet: termSheet,
          settlement_date: settlementDate,
          pricing_method: pricingMethod,
          ytm: pricingMethod === "YTM" ? ytmInput : undefined,
          compounding,
          curve: pricingMethod === "CURVE" ? curveInput : undefined,
          credit_spread: pricingMethod === "CURVE" ? creditSpread : undefined,
        }),
        bondForgeApi.generateCashFlows({ term_sheet: termSheet }),
        bondForgeApi.analyzeRisk({
          term_sheet: termSheet,
          settlement_date: settlementDate,
          pricing_method: pricingMethod,
          ytm: pricingMethod === "YTM" ? ytmInput : undefined,
          compounding,
          curve: pricingMethod === "CURVE" ? curveInput : undefined,
          credit_spread: pricingMethod === "CURVE" ? creditSpread : undefined,
        }),
      ]);
      setPriceResult(pRes);
      setCashFlowsResult(cfRes);
      setRiskResult(rRes);
    });
  };

  const handleSolveYield = async () => {
    await runWithErrorHandling("yield", async () => {
      const yRes = await bondForgeApi.analyzeYields({
        term_sheet: termSheet,
        settlement_date: settlementDate,
        target_price: targetPrice,
        quote_type: quoteType,
        compounding,
      });
      setYieldResult(yRes);
    });
  };

  const handleValidateCurve = async () => {
    if (!snapshot) {
      setErrorBanner({
        code: "MISSING_SNAPSHOT",
        message: "No Market Snapshot loaded.",
      });
      return;
    }
    await runWithErrorHandling("curve", async () => {
      const snapRes = await bondForgeApi.validateSnapshot(snapshot);
      setSnapshotHash(snapRes.content_hash);
      const cRes = await bondForgeApi.validateCurve(buildCurveInputFromSnapshot(snapshot));
      setCurveResult(cRes);
    });
  };

  const handleEvaluateDemand = async (dsOverride?: DemandDataset | null) => {
    const activeDs = dsOverride !== undefined ? dsOverride : demandDataset;
    await runWithErrorHandling("demand", async () => {
      const res = await bondForgeApi.evaluateDemand({
        bond_id: termSheet.bond_id,
        arc_pair: [
          {
            price: arcP1,
            quantity: arcQ1,
            unit_price: "per_100_face_value",
            unit_quantity: "crore_inr_notional",
          },
          {
            price: arcP2,
            quantity: arcQ2,
            unit_price: "per_100_face_value",
            unit_quantity: "crore_inr_notional",
          },
        ],
        dataset: activeDs,
        min_observations: 5,
        confidence_level: 0.95,
        run_holdout_validation: Boolean(activeDs && activeDs.observations.length >= 7),
      });
      setDemandResult(res);
    });
  };

  const loadPresetBond = (idx: number) => {
    const preset = demoData?.bonds?.[idx];
    if (!preset) return;
    setTermSheet(preset.term_sheet);
    setSettlementDate(preset.settlement_date);
    setYtmInput(preset.default_ytm);
    setErrorBanner(null);
  };

  const navTabs: Array<{ id: TabId; label: string }> = [
    { id: "overview", label: "Overview" },
    { id: "pricing", label: "Bond Pricing" },
    { id: "cashflows", label: "Cash Flows" },
    { id: "curve", label: "Yield Curve" },
    { id: "risk", label: "Risk Analytics" },
    { id: "demand", label: "Demand Analytics" },
  ];

  return (
    <div className="min-h-screen bg-[#070c17] text-slate-100">
      {/* Top Institutional Header */}
      <header className="border-b border-slate-800/90 bg-[#0b1222]">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-md border border-blue-500/40 bg-gradient-to-br from-blue-600/25 to-violet-600/25 text-sm font-bold text-blue-300">
              BF
            </div>
            <div>
              <h1 className="text-base font-semibold tracking-tight text-slate-100">
                BONDForge Terminal
              </h1>
              <p className="text-xs text-slate-400">
                High-Precision Fixed-Income Pricing, Curve &amp; Risk Engine
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3 text-xs">
            <span className="inline-flex items-center gap-2 rounded-md border border-slate-700 bg-[#0f172a] px-2.5 py-1 text-slate-300">
              <span
                className={`h-2 w-2 rounded-full ${
                  health?.engine_available ? "bg-emerald-400" : "bg-amber-400"
                }`}
                aria-hidden="true"
              />
              {health ? `Engine v${health.version} Online` : "Connecting..."}
            </span>
            <span className="rounded-md border border-slate-700 bg-[#0f172a] px-2.5 py-1 font-mono-num text-slate-300">
              Audit Runs: {audit?.total_calculations ?? 0}
            </span>
          </div>
        </div>

        {/* Navigation Bar */}
        <nav
          aria-label="Primary sections"
          className="mx-auto flex max-w-7xl gap-1 overflow-x-auto px-4 sm:px-6"
        >
          {navTabs.map((tab) => {
            const active = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveTab(tab.id)}
                aria-current={active ? "page" : undefined}
                className={`whitespace-nowrap border-b-2 px-4 py-2.5 text-xs font-medium transition-colors ${
                  active
                    ? "border-blue-500 text-blue-300"
                    : "border-transparent text-slate-400 hover:border-slate-700 hover:text-slate-200"
                }`}
              >
                {tab.label}
              </button>
            );
          })}
        </nav>
      </header>

      <main className="mx-auto max-w-7xl space-y-6 px-4 py-6 sm:px-6">
        {/* Global Status / Error Banner */}
        {errorBanner && (
          <div
            role="alert"
            className="flex items-start justify-between gap-4 rounded-lg border border-rose-500/40 bg-rose-950/40 px-4 py-3 text-sm text-rose-200"
          >
            <div>
              <span className="font-mono-num text-xs font-semibold text-rose-300">
                [{errorBanner.code}]{" "}
              </span>
              <span>{errorBanner.message}</span>
            </div>
            <button
              type="button"
              onClick={() => setErrorBanner(null)}
              className="text-xs text-rose-300 underline hover:text-rose-100"
            >
              Dismiss
            </button>
          </div>
        )}

        {/* OVERVIEW TAB */}
        {activeTab === "overview" && (
          <section aria-labelledby="overview-heading" className="space-y-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 id="overview-heading" className="text-lg font-semibold text-slate-100">
                  Desk Overview
                </h2>
                <p className="text-xs text-slate-400">
                  Live backend calculation summary, market snapshot health, and audit trail.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setActiveTab("pricing")}
                className="rounded-md bg-blue-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-blue-500"
              >
                Open Bond Pricer
              </button>
            </div>

            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-4">
                <p className="text-xs text-slate-400">Active Instrument</p>
                <p className="mt-1 font-mono-num text-sm font-semibold text-slate-100">
                  {priceResult?.bond_id ?? termSheet.bond_id}
                </p>
                <p className="mt-1 text-xs text-slate-400">
                  Clean: {formatExact(priceResult?.clean_price)}
                </p>
              </div>
              <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-4">
                <p className="text-xs text-slate-400">Total Calculations</p>
                <p className="mt-1 font-mono-num text-2xl font-semibold text-blue-300">
                  {audit?.total_calculations ?? 0}
                </p>
                <p className="mt-1 text-xs text-slate-400">Recorded in audit trail</p>
              </div>
              <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-4">
                <p className="text-xs text-slate-400">Market Snapshot Status</p>
                <p className="mt-1 font-mono-num text-sm font-semibold text-violet-300">
                  {snapshot ? snapshot.snapshot_id : "None Loaded"}
                </p>
                <p className="mt-1 text-xs text-slate-400">
                  {snapshot ? `${snapshot.quotes.length} quotes (${snapshot.currency})` : "Upload or load demo"}
                </p>
              </div>
              <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-4">
                <p className="text-xs text-slate-400">Backend Engine Modules</p>
                <p className="mt-1 font-mono-num text-2xl font-semibold text-emerald-300">
                  {health?.modules.length ?? 0}
                </p>
                <p className="mt-1 text-xs text-slate-400">Decimal prec=28 deterministic</p>
              </div>
            </div>

            <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-4">
              <h3 className="mb-3 text-sm font-semibold text-slate-200">
                Recent Calculation Audit Records
              </h3>
              <div
                tabIndex={0}
                role="region"
                aria-label="Recent audit activity"
                className="table-wrapper"
              >
                <table className="text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-800 text-slate-400">
                      <th className="px-3 py-2 font-medium">Calc ID</th>
                      <th className="px-3 py-2 font-medium">Instrument</th>
                      <th className="px-3 py-2 font-medium">Method</th>
                      <th className="px-3 py-2 font-medium">Snapshot Ref</th>
                      <th className="px-3 py-2 font-medium">Timestamp (UTC)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {(audit?.recent_records ?? []).length === 0 ? (
                      <tr>
                        <td colSpan={5} className="px-3 py-6 text-center text-slate-400">
                          No calculations executed yet. Run Bond Pricing or Curve Validation to log audit records.
                        </td>
                      </tr>
                    ) : (
                      audit!.recent_records.map((rec) => (
                        <tr key={rec.calculation_id} className="hover:bg-slate-900/50">
                          <td className="px-3 py-2 font-mono-num text-blue-300">
                            {rec.calculation_id}
                          </td>
                          <td className="px-3 py-2 font-mono-num">{rec.instrument_id}</td>
                          <td className="px-3 py-2">{rec.pricing_method}</td>
                          <td className="px-3 py-2 font-mono-num text-slate-300">
                            {rec.snapshot_reference ?? "—"}
                          </td>
                          <td className="px-3 py-2 font-mono-num text-slate-400">
                            {rec.timestamp}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </section>
        )}

        {/* BOND PRICING & RESULTS TAB */}
        {activeTab === "pricing" && (
          <section aria-labelledby={formHeadingId} className="grid gap-6 lg:grid-cols-12">
            <div className="space-y-4 rounded-lg border border-slate-800 bg-[#0b1324] p-5 lg:col-span-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 id={formHeadingId} className="text-base font-semibold text-slate-100">
                  Term Sheet &amp; Pricing Inputs
                </h2>
                {demoData?.bonds && (
                  <div className="flex flex-wrap gap-1.5">
                    {demoData.bonds.map((b, i) => (
                      <button
                        key={b.term_sheet.bond_id}
                        type="button"
                        onClick={() => loadPresetBond(i)}
                        className="rounded border border-slate-700 bg-[#0f172a] px-2 py-1 text-[11px] text-slate-300 hover:border-blue-500 hover:text-blue-200"
                      >
                        Demo {i + 1}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              <form onSubmit={handleCalculateAll} className="space-y-4" noValidate>
                <div className="grid gap-3 sm:grid-cols-2">
                  <div>
                    <label htmlFor="bond_id" className="mb-1 block text-xs text-slate-300">
                      Bond ID <span aria-hidden="true">*</span>
                    </label>
                    <input
                      id="bond_id"
                      name="bond_id"
                      type="text"
                      required
                      aria-invalid={touchedFields.bond_id && !termSheet.bond_id.trim()}
                      value={termSheet.bond_id}
                      onBlur={() => setTouchedFields((s) => ({ ...s, bond_id: true }))}
                      onChange={(e) => setTermSheet({ ...termSheet, bond_id: e.target.value })}
                      className="w-full rounded border border-slate-700 bg-[#070c17] px-2.5 py-2 text-xs font-mono-num text-slate-100"
                    />
                  </div>
                  <div>
                    <label htmlFor="face_value" className="mb-1 block text-xs text-slate-300">
                      Face Value ({termSheet.currency}) <span aria-hidden="true">*</span>
                    </label>
                    <input
                      id="face_value"
                      name="face_value"
                      type="text"
                      inputMode="decimal"
                      required
                      aria-invalid={touchedFields.face_value && Number(termSheet.face_value) <= 0}
                      value={termSheet.face_value}
                      onBlur={() => setTouchedFields((s) => ({ ...s, face_value: true }))}
                      onChange={(e) => setTermSheet({ ...termSheet, face_value: e.target.value })}
                      className="w-full rounded border border-slate-700 bg-[#070c17] px-2.5 py-2 text-xs font-mono-num text-slate-100"
                    />
                  </div>
                </div>

                <div className="grid gap-3 sm:grid-cols-2">
                  <div>
                    <label htmlFor="coupon_rate" className="mb-1 block text-xs text-slate-300">
                      Coupon Rate (decimal, e.g. 0.08)
                    </label>
                    <input
                      id="coupon_rate"
                      name="coupon_rate"
                      type="text"
                      inputMode="decimal"
                      value={termSheet.coupon_rate}
                      onChange={(e) => setTermSheet({ ...termSheet, coupon_rate: e.target.value })}
                      className="w-full rounded border border-slate-700 bg-[#070c17] px-2.5 py-2 text-xs font-mono-num text-slate-100"
                    />
                  </div>
                  <div>
                    <label htmlFor="frequency" className="mb-1 block text-xs text-slate-300">
                      Coupon Frequency
                    </label>
                    <select
                      id="frequency"
                      name="frequency"
                      value={termSheet.frequency}
                      onChange={(e) =>
                        setTermSheet({
                          ...termSheet,
                          frequency: Number(e.target.value) as CouponFrequency,
                        })
                      }
                      className="w-full rounded border border-slate-700 bg-[#070c17] px-2.5 py-2 text-xs text-slate-100"
                    >
                      <option value={1}>Annual (1)</option>
                      <option value={2}>Semi-Annual (2)</option>
                      <option value={4}>Quarterly (4)</option>
                      <option value={12}>Monthly (12)</option>
                      <option value={0}>At Maturity (0)</option>
                    </select>
                  </div>
                </div>

                <div className="grid gap-3 sm:grid-cols-3">
                  <div>
                    <label htmlFor="issue_date" className="mb-1 block text-xs text-slate-300">
                      Issue Date
                    </label>
                    <input
                      id="issue_date"
                      name="issue_date"
                      type="date"
                      value={termSheet.issue_date}
                      onChange={(e) => setTermSheet({ ...termSheet, issue_date: e.target.value })}
                      className="w-full rounded border border-slate-700 bg-[#070c17] px-2 py-2 text-xs font-mono-num text-slate-100"
                    />
                  </div>
                  <div>
                    <label htmlFor="maturity_date" className="mb-1 block text-xs text-slate-300">
                      Maturity Date
                    </label>
                    <input
                      id="maturity_date"
                      name="maturity_date"
                      type="date"
                      value={termSheet.maturity_date}
                      onChange={(e) => setTermSheet({ ...termSheet, maturity_date: e.target.value })}
                      className="w-full rounded border border-slate-700 bg-[#070c17] px-2 py-2 text-xs font-mono-num text-slate-100"
                    />
                  </div>
                  <div>
                    <label htmlFor="settlement_date" className="mb-1 block text-xs text-slate-300">
                      Settlement Date
                    </label>
                    <input
                      id="settlement_date"
                      name="settlement_date"
                      type="date"
                      value={settlementDate}
                      onChange={(e) => setSettlementDate(e.target.value)}
                      className="w-full rounded border border-slate-700 bg-[#070c17] px-2 py-2 text-xs font-mono-num text-slate-100"
                    />
                  </div>
                </div>

                <div className="grid gap-3 sm:grid-cols-2">
                  <div>
                    <label htmlFor="day_count" className="mb-1 block text-xs text-slate-300">
                      Day-Count Convention
                    </label>
                    <select
                      id="day_count"
                      name="day_count"
                      value={termSheet.day_count}
                      onChange={(e) =>
                        setTermSheet({
                          ...termSheet,
                          day_count: e.target.value as DayCountConvention,
                        })
                      }
                      className="w-full rounded border border-slate-700 bg-[#070c17] px-2.5 py-2 text-xs text-slate-100"
                    >
                      <option value="30/360_US">30/360 US</option>
                      <option value="30E/360">30E/360</option>
                      <option value="30E/360_ISDA">30E/360 ISDA</option>
                      <option value="ACT/365F">ACT/365 Fixed</option>
                      <option value="ACT/360">ACT/360</option>
                      <option value="ACT/ACT_ISDA">ACT/ACT ISDA</option>
                      <option value="ACT/ACT_ICMA">ACT/ACT ICMA</option>
                    </select>
                  </div>
                  <div>
                    <label htmlFor="compounding" className="mb-1 block text-xs text-slate-300">
                      Compounding
                    </label>
                    <select
                      id="compounding"
                      name="compounding"
                      value={compounding}
                      onChange={(e) => setCompounding(e.target.value as CompoundingConvention)}
                      className="w-full rounded border border-slate-700 bg-[#070c17] px-2.5 py-2 text-xs text-slate-100"
                    >
                      <option value="PERIODIC">Periodic</option>
                      <option value="CONTINUOUS">Continuous</option>
                    </select>
                  </div>
                </div>

                <fieldset className="rounded border border-slate-800 p-3">
                  <legend className="px-1 text-xs font-medium text-slate-300">
                    Pricing Methodology
                  </legend>
                  <div className="flex flex-wrap gap-4 text-xs">
                    <label className="inline-flex items-center gap-2">
                      <input
                        type="radio"
                        name="pricing_method"
                        checked={pricingMethod === "YTM"}
                        onChange={() => setPricingMethod("YTM")}
                        className="accent-blue-500"
                      />
                      Flat YTM
                    </label>
                    <label className="inline-flex items-center gap-2">
                      <input
                        type="radio"
                        name="pricing_method"
                        checked={pricingMethod === "CURVE"}
                        onChange={() => setPricingMethod("CURVE")}
                        className="accent-violet-500"
                      />
                      Market Discount Curve
                    </label>
                  </div>

                  {pricingMethod === "YTM" ? (
                    <div className="mt-3">
                      <label htmlFor="ytm_input" className="mb-1 block text-xs text-slate-300">
                        Yield to Maturity (decimal, e.g. 0.0785)
                      </label>
                      <input
                        id="ytm_input"
                        name="ytm"
                        type="text"
                        inputMode="decimal"
                        value={ytmInput}
                        onChange={(e) => setYtmInput(e.target.value)}
                        className="w-full rounded border border-slate-700 bg-[#070c17] px-2.5 py-2 text-xs font-mono-num text-slate-100"
                      />
                    </div>
                  ) : (
                    <div className="mt-3">
                      <label htmlFor="credit_spread" className="mb-1 block text-xs text-slate-300">
                        Continuous Credit Spread (decimal)
                      </label>
                      <input
                        id="credit_spread"
                        name="credit_spread"
                        type="text"
                        inputMode="decimal"
                        value={creditSpread}
                        onChange={(e) => setCreditSpread(e.target.value)}
                        className="w-full rounded border border-slate-700 bg-[#070c17] px-2.5 py-2 text-xs font-mono-num text-slate-100"
                      />
                    </div>
                  )}
                </fieldset>

                <button
                  type="submit"
                  disabled={loadingAction === "pricing"}
                  className="w-full rounded-md bg-blue-600 px-4 py-2.5 text-xs font-semibold text-white hover:bg-blue-500 disabled:opacity-50"
                >
                  {loadingAction === "pricing"
                    ? "Calculating via Engine..."
                    : "Price Bond, Generate Schedule & Risk"}
                </button>
              </form>
            </div>

            {/* Pricing Results + Yield Solver */}
            <div className="space-y-6 lg:col-span-7">
              <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-5">
                <h2 className="mb-4 text-base font-semibold text-slate-100">
                  Valuation Output (Exact Backend Precision)
                </h2>
                {!priceResult ? (
                  <p className="text-xs text-slate-400">
                    Submit the pricing form to inspect Dirty Price, Clean Price, Accrued Interest, and provenance metadata.
                  </p>
                ) : (
                  <div className="space-y-4">
                    <div className="grid gap-3 sm:grid-cols-3">
                      <div className="rounded border border-slate-800 bg-[#070c17] p-3">
                        <p className="text-[11px] text-slate-400">Clean Price</p>
                        <p className="mt-1 break-all font-mono-num text-sm font-semibold text-blue-300">
                          {priceResult.clean_price}
                        </p>
                      </div>
                      <div className="rounded border border-slate-800 bg-[#070c17] p-3">
                        <p className="text-[11px] text-slate-400">Dirty Price</p>
                        <p className="mt-1 break-all font-mono-num text-sm font-semibold text-slate-100">
                          {priceResult.dirty_price}
                        </p>
                      </div>
                      <div className="rounded border border-slate-800 bg-[#070c17] p-3">
                        <p className="text-[11px] text-slate-400">Accrued Interest</p>
                        <p className="mt-1 break-all font-mono-num text-sm font-semibold text-violet-300">
                          {priceResult.accrued_interest}
                        </p>
                      </div>
                    </div>

                    <dl className="grid gap-2 text-xs sm:grid-cols-2">
                      <div className="flex justify-between rounded bg-[#070c17] px-3 py-2">
                        <dt className="text-slate-400">Methodology</dt>
                        <dd className="font-mono-num text-slate-200">{priceResult.pricing_method}</dd>
                      </div>
                      <div className="flex justify-between rounded bg-[#070c17] px-3 py-2">
                        <dt className="text-slate-400">YTM</dt>
                        <dd className="font-mono-num text-slate-200">
                          {priceResult.ytm ?? "N/A (Curve Priced)"}
                        </dd>
                      </div>
                      <div className="flex justify-between rounded bg-[#070c17] px-3 py-2">
                        <dt className="text-slate-400">Remaining Cash Flows</dt>
                        <dd className="font-mono-num text-slate-200">{priceResult.remaining_cashflows}</dd>
                      </div>
                      <div className="flex justify-between rounded bg-[#070c17] px-3 py-2">
                        <dt className="text-slate-400">Ex-Dividend Flag</dt>
                        <dd className="font-mono-num text-slate-200">
                          {String(priceResult.is_ex_dividend)}
                        </dd>
                      </div>
                    </dl>
                  </div>
                )}
              </div>

              {/* Yield Solver Card */}
              <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-5">
                <h3 className="mb-3 text-sm font-semibold text-slate-100">
                  Inverse Yield Solver (YTM / YTC / YTP / YTW)
                </h3>
                <div className="flex flex-wrap items-end gap-3">
                  <div className="min-w-[140px] flex-1">
                    <label htmlFor="target_price" className="mb-1 block text-xs text-slate-300">
                      Target Market Price
                    </label>
                    <input
                      id="target_price"
                      type="text"
                      inputMode="decimal"
                      value={targetPrice}
                      onChange={(e) => setTargetPrice(e.target.value)}
                      className="w-full rounded border border-slate-700 bg-[#070c17] px-2.5 py-2 text-xs font-mono-num text-slate-100"
                    />
                  </div>
                  <div className="min-w-[120px]">
                    <label htmlFor="quote_type" className="mb-1 block text-xs text-slate-300">
                      Quote Basis
                    </label>
                    <select
                      id="quote_type"
                      value={quoteType}
                      onChange={(e) => setQuoteType(e.target.value as PriceQuoteType)}
                      className="w-full rounded border border-slate-700 bg-[#070c17] px-2.5 py-2 text-xs text-slate-100"
                    >
                      <option value="CLEAN">Clean</option>
                      <option value="DIRTY">Dirty</option>
                    </select>
                  </div>
                  <button
                    type="button"
                    disabled={loadingAction === "yield"}
                    onClick={handleSolveYield}
                    className="rounded-md border border-violet-500/50 bg-violet-600/20 px-4 py-2 text-xs font-medium text-violet-200 hover:bg-violet-600/30"
                  >
                    {loadingAction === "yield" ? "Solving..." : "Solve Yields"}
                  </button>
                </div>

                {yieldResult && (
                  <div className="mt-4 grid gap-3 sm:grid-cols-4">
                    <div className="rounded bg-[#070c17] p-2.5 text-xs">
                      <p className="text-slate-400">YTM</p>
                      <p className="mt-1 break-all font-mono-num text-slate-100">
                        {yieldResult.result.ytm}
                      </p>
                    </div>
                    <div className="rounded bg-[#070c17] p-2.5 text-xs">
                      <p className="text-slate-400">YTC</p>
                      <p className="mt-1 break-all font-mono-num text-slate-100">
                        {yieldResult.result.ytc ?? "N/A"}
                      </p>
                    </div>
                    <div className="rounded bg-[#070c17] p-2.5 text-xs">
                      <p className="text-slate-400">YTP</p>
                      <p className="mt-1 break-all font-mono-num text-slate-100">
                        {yieldResult.result.ytp ?? "N/A"}
                      </p>
                    </div>
                    <div className="rounded bg-[#070c17] p-2.5 text-xs">
                      <p className="text-slate-400">YTW ({yieldResult.result.worst_event_type})</p>
                      <p className="mt-1 break-all font-mono-num text-blue-300">
                        {yieldResult.result.ytw ?? "N/A"}
                      </p>
                    </div>
                  </div>
                )}
              </div>
            </div>
          </section>
        )}

        {/* CASH FLOWS TAB */}
        {activeTab === "cashflows" && (
          <section className="space-y-4 rounded-lg border border-slate-800 bg-[#0b1324] p-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-base font-semibold text-slate-100">
                  Cash-Flow Schedule Analysis
                </h2>
                <p className="text-xs text-slate-400">
                  Accrual periods, unadjusted vs. adjusted payment dates, coupon &amp; principal amortization.
                </p>
              </div>
              {cashFlowsResult && (
                <div className="flex gap-4 text-xs font-mono-num">
                  <span className="text-slate-300">
                    Total Coupon: <strong className="text-blue-300">{cashFlowsResult.total_coupon}</strong>
                  </span>
                  <span className="text-slate-300">
                    Total Principal:{" "}
                    <strong className="text-emerald-300">{cashFlowsResult.total_principal}</strong>
                  </span>
                </div>
              )}
            </div>

            {!cashFlowsResult ? (
              <p className="text-xs text-slate-400">
                Run Bond Pricing to generate the full contractual schedule for {termSheet.bond_id}.
              </p>
            ) : (
              <div
                tabIndex={0}
                role="region"
                aria-label="Contractual cash-flow schedule"
                className="table-wrapper"
              >
                <table className="text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-800 text-slate-400">
                      <th className="px-3 py-2">#</th>
                      <th className="px-3 py-2">Accrual Start</th>
                      <th className="px-3 py-2">Accrual End</th>
                      <th className="px-3 py-2">Payment Date</th>
                      <th className="px-3 py-2">Rate</th>
                      <th className="px-3 py-2">Coupon Amt</th>
                      <th className="px-3 py-2">Principal Amt</th>
                      <th className="px-3 py-2">Total Flow</th>
                      <th className="px-3 py-2">Rem. Principal</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70 font-mono-num">
                    {cashFlowsResult.schedule.cashflows.map((cf, idx) => (
                      <tr key={idx} className="hover:bg-slate-900/40">
                        <td className="px-3 py-2 text-slate-400">{idx + 1}</td>
                        <td className="px-3 py-2">{cf.accrual_start}</td>
                        <td className="px-3 py-2">{cf.accrual_end}</td>
                        <td className="px-3 py-2 text-blue-300">{cf.payment_date}</td>
                        <td className="px-3 py-2">{cf.coupon_rate}</td>
                        <td className="px-3 py-2">{cf.coupon_amount}</td>
                        <td className="px-3 py-2">{cf.principal_amount}</td>
                        <td className="px-3 py-2 font-semibold">{cf.total_amount}</td>
                        <td className="px-3 py-2 text-slate-300">{cf.remaining_principal}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        )}

        {/* YIELD CURVE TAB */}
        {activeTab === "curve" && (
          <section className="space-y-6">
            <div className="flex flex-wrap items-end justify-between gap-4 rounded-lg border border-slate-800 bg-[#0b1324] p-5">
              <div>
                <h2 className="text-base font-semibold text-slate-100">
                  Market Yield Curve Engine
                </h2>
                <p className="text-xs text-slate-400">
                  Snapshot: {snapshot?.snapshot_id ?? "None"}{" "}
                  {snapshotHash ? `(SHA256: ${snapshotHash.slice(0, 14)}...)` : ""}
                </p>
              </div>
              <div className="flex flex-wrap items-end gap-3">
                <div>
                  <label htmlFor="curve_interp" className="mb-1 block text-xs text-slate-300">
                    Interpolation
                  </label>
                  <select
                    id="curve_interp"
                    value={curveInterp}
                    onChange={(e) =>
                      setCurveInterp(e.target.value as "LINEAR_ZERO" | "LOG_LINEAR_DF")
                    }
                    className="rounded border border-slate-700 bg-[#070c17] px-2.5 py-2 text-xs text-slate-100"
                  >
                    <option value="LOG_LINEAR_DF">Log-Linear DF</option>
                    <option value="LINEAR_ZERO">Linear Zero</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="curve_extrap" className="mb-1 block text-xs text-slate-300">
                    Extrapolation
                  </label>
                  <select
                    id="curve_extrap"
                    value={curveExtrap}
                    onChange={(e) => setCurveExtrap(e.target.value as "NONE" | "FLAT_FORWARD")}
                    className="rounded border border-slate-700 bg-[#070c17] px-2.5 py-2 text-xs text-slate-100"
                  >
                    <option value="FLAT_FORWARD">Flat Forward</option>
                    <option value="NONE">None</option>
                  </select>
                </div>
                <button
                  type="button"
                  disabled={loadingAction === "curve"}
                  onClick={handleValidateCurve}
                  className="rounded-md bg-blue-600 px-4 py-2 text-xs font-semibold text-white hover:bg-blue-500"
                >
                  {loadingAction === "curve" ? "Validating..." : "Validate Snapshot & Build Curve"}
                </button>
              </div>
            </div>

            {curveResult && (
              <>
                <div className="grid gap-6 lg:grid-cols-2">
                  <DataChart
                    title="Zero Rate Term Structure"
                    xLabel="Maturity (Years)"
                    yLabel="Zero Rate"
                    series={[
                      {
                        name: "Zero Rate",
                        color: "#3b82f6",
                        points: curveResult.nodes.map((n) => ({
                          x: Number(n.year_fraction),
                          y: Number(n.zero_rate),
                        })),
                      },
                    ]}
                  />
                  <DataChart
                    title="Discount Factor Curve DF(t)"
                    xLabel="Maturity (Years)"
                    yLabel="Discount Factor"
                    series={[
                      {
                        name: "Discount Factor",
                        color: "#8b5cf6",
                        points: curveResult.nodes.map((n) => ({
                          x: Number(n.year_fraction),
                          y: Number(n.discount_factor),
                        })),
                      },
                    ]}
                  />
                </div>

                <div className="grid gap-6 lg:grid-cols-2">
                  <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-4">
                    <h3 className="mb-3 text-sm font-semibold text-slate-200">Curve Nodes</h3>
                    <div tabIndex={0} role="region" aria-label="Curve nodes" className="table-wrapper">
                      <table className="text-left text-xs">
                        <thead>
                          <tr className="border-b border-slate-800 text-slate-400">
                            <th className="px-3 py-2">Maturity</th>
                            <th className="px-3 py-2">Tenor (Y)</th>
                            <th className="px-3 py-2">Zero Rate</th>
                            <th className="px-3 py-2">Discount Factor</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-800/70 font-mono-num">
                          {curveResult.nodes.map((n) => (
                            <tr key={n.maturity_date}>
                              <td className="px-3 py-2">{n.maturity_date}</td>
                              <td className="px-3 py-2">{Number(n.year_fraction).toFixed(4)}</td>
                              <td className="px-3 py-2 text-blue-300">{n.zero_rate}</td>
                              <td className="px-3 py-2 text-violet-300">{n.discount_factor}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>

                  <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-4">
                    <h3 className="mb-3 text-sm font-semibold text-slate-200">
                      Implied Forward Rate Segments
                    </h3>
                    <div
                      tabIndex={0}
                      role="region"
                      aria-label="Implied forward segments"
                      className="table-wrapper"
                    >
                      <table className="text-left text-xs">
                        <thead>
                          <tr className="border-b border-slate-800 text-slate-400">
                            <th className="px-3 py-2">Interval</th>
                            <th className="px-3 py-2">Simple</th>
                            <th className="px-3 py-2">Annual</th>
                            <th className="px-3 py-2">Continuous</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-800/70 font-mono-num">
                          {curveResult.forward_segments.map((f) => (
                            <tr key={`${f.start_date}-${f.end_date}`}>
                              <td className="px-3 py-2">
                                {f.start_date} → {f.end_date}
                              </td>
                              <td className="px-3 py-2">{Number(f.simple_forward).toFixed(6)}</td>
                              <td className="px-3 py-2">{Number(f.periodic_annual_forward).toFixed(6)}</td>
                              <td className="px-3 py-2 text-blue-300">
                                {Number(f.continuous_forward).toFixed(6)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                </div>
              </>
            )}
          </section>
        )}

        {/* RISK ANALYTICS TAB */}
        {activeTab === "risk" && (
          <section className="space-y-6">
            {!riskResult ? (
              <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-5 text-xs text-slate-400">
                Run Bond Pricing first to compute Duration, Convexity, DV01/PV01, and Yield Sensitivity scenarios.
              </div>
            ) : (
              <>
                {riskResult.pricing_method === "YTM" && riskResult.duration && riskResult.convexity && riskResult.risk_measures && (
                  <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
                    <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-4">
                      <p className="text-xs text-slate-400">Macaulay Duration</p>
                      <p className="mt-1 break-all font-mono-num text-sm font-semibold text-blue-300">
                        {riskResult.duration.macaulay_duration}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-4">
                      <p className="text-xs text-slate-400">Modified Duration</p>
                      <p className="mt-1 break-all font-mono-num text-sm font-semibold text-slate-100">
                        {riskResult.duration.modified_duration}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-4">
                      <p className="text-xs text-slate-400">Convexity</p>
                      <p className="mt-1 break-all font-mono-num text-sm font-semibold text-violet-300">
                        {riskResult.convexity.convexity}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-4">
                      <p className="text-xs text-slate-400">DV01 (Analytic)</p>
                      <p className="mt-1 break-all font-mono-num text-sm font-semibold text-emerald-300">
                        {riskResult.risk_measures.dv01_analytic}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-4">
                      <p className="text-xs text-slate-400">PV01 (Central Bump)</p>
                      <p className="mt-1 break-all font-mono-num text-sm font-semibold text-emerald-300">
                        {riskResult.risk_measures.pv01}
                      </p>
                    </div>
                  </div>
                )}

                {riskResult.curve_effective_risk && (
                  <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                    <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-4">
                      <p className="text-xs text-slate-400">Effective Duration (Curve)</p>
                      <p className="mt-1 break-all font-mono-num text-sm font-semibold text-blue-300">
                        {riskResult.curve_effective_risk.effective_duration}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-4">
                      <p className="text-xs text-slate-400">Effective Convexity</p>
                      <p className="mt-1 break-all font-mono-num text-sm font-semibold text-violet-300">
                        {riskResult.curve_effective_risk.effective_convexity}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-4">
                      <p className="text-xs text-slate-400">Curve DV01 (1 bp)</p>
                      <p className="mt-1 break-all font-mono-num text-sm font-semibold text-emerald-300">
                        {riskResult.curve_effective_risk.dv01}
                      </p>
                    </div>
                    <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-4">
                      <p className="text-xs text-slate-400">Curve PV01 (1 bp)</p>
                      <p className="mt-1 break-all font-mono-num text-sm font-semibold text-emerald-300">
                        {riskResult.curve_effective_risk.pv01}
                      </p>
                    </div>
                  </div>
                )}

                {riskResult.sensitivity && (
                  <div className="grid gap-6 lg:grid-cols-2">
                    <DataChart
                      title="Yield Shock Repricing vs. Duration Approximation"
                      xLabel="Shock (bps)"
                      yLabel="Dirty Price"
                      series={[
                        {
                          name: "Exact Repriced",
                          color: "#3b82f6",
                          points: riskResult.sensitivity.scenarios.map((s) => ({
                            x: Number(s.shock_bps),
                            y: Number(s.shocked_dirty_price),
                          })),
                        },
                        {
                          name: "Duration Approx",
                          color: "#8b5cf6",
                          dashed: true,
                          points: riskResult.sensitivity.scenarios.map((s) => ({
                            x: Number(s.shock_bps),
                            y: Number(s.base_dirty_price) + Number(s.duration_approx_change),
                          })),
                        },
                      ]}
                    />

                    <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-4">
                      <h3 className="mb-3 text-sm font-semibold text-slate-200">
                        Yield Shock Scenario Matrix
                      </h3>
                      <div
                        tabIndex={0}
                        role="region"
                        aria-label="Yield shock matrix"
                        className="table-wrapper"
                      >
                        <table className="text-left text-xs">
                          <thead>
                            <tr className="border-b border-slate-800 text-slate-400">
                              <th className="px-2.5 py-2">Shock (bps)</th>
                              <th className="px-2.5 py-2">Dirty Price</th>
                              <th className="px-2.5 py-2">Exact dP</th>
                              <th className="px-2.5 py-2">Dur+Conv Est</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-800/70 font-mono-num">
                            {riskResult.sensitivity.scenarios.map((s) => (
                              <tr key={s.shock_bps}>
                                <td className="px-2.5 py-2">{s.shock_bps}</td>
                                <td className="px-2.5 py-2">{Number(s.shocked_dirty_price).toFixed(6)}</td>
                                <td className="px-2.5 py-2">{Number(s.exact_price_change).toFixed(6)}</td>
                                <td className="px-2.5 py-2 text-violet-300">
                                  {Number(s.duration_convexity_approx_change).toFixed(6)}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  </div>
                )}
              </>
            )}
          </section>
        )}

        {/* DEMAND ANALYTICS TAB */}
        {activeTab === "demand" && (
          <section className="space-y-6">
            <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-slate-800 bg-[#0b1324] p-5">
              <div>
                <h2 className="text-base font-semibold text-slate-100">
                  Economic Price Elasticity of Demand
                </h2>
                <p className="text-xs text-slate-400">
                  Independent of duration/convexity; computed strictly from observed (Price, Quantity) datasets.
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => handleEvaluateDemand(null)}
                  className="rounded-md border border-slate-700 bg-[#0f172a] px-3 py-2 text-xs text-slate-200 hover:border-blue-500"
                >
                  Check Availability / Arc Only
                </button>
                {demoData?.synthetic_demand && (
                  <button
                    type="button"
                    onClick={() => {
                      setDemandDataset(demoData.synthetic_demand ?? null);
                      handleEvaluateDemand(demoData.synthetic_demand ?? null);
                    }}
                    className="rounded-md bg-violet-600 px-3 py-2 text-xs font-medium text-white hover:bg-violet-500"
                  >
                    Load Labelled Synthetic Demo &amp; Estimate
                  </button>
                )}
              </div>
            </div>

            {/* Arc Pair Controls */}
            <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-4">
              <h3 className="mb-3 text-sm font-semibold text-slate-200">
                Arc Elasticity Observation Pair
              </h3>
              <div className="grid gap-3 sm:grid-cols-4">
                <div>
                  <label htmlFor="arc_p1" className="mb-1 block text-xs text-slate-400">
                    Price P1
                  </label>
                  <input
                    id="arc_p1"
                    type="text"
                    value={arcP1}
                    onChange={(e) => setArcP1(e.target.value)}
                    className="w-full rounded border border-slate-700 bg-[#070c17] px-2.5 py-2 text-xs font-mono-num"
                  />
                </div>
                <div>
                  <label htmlFor="arc_q1" className="mb-1 block text-xs text-slate-400">
                    Quantity Q1
                  </label>
                  <input
                    id="arc_q1"
                    type="text"
                    value={arcQ1}
                    onChange={(e) => setArcQ1(e.target.value)}
                    className="w-full rounded border border-slate-700 bg-[#070c17] px-2.5 py-2 text-xs font-mono-num"
                  />
                </div>
                <div>
                  <label htmlFor="arc_p2" className="mb-1 block text-xs text-slate-400">
                    Price P2
                  </label>
                  <input
                    id="arc_p2"
                    type="text"
                    value={arcP2}
                    onChange={(e) => setArcP2(e.target.value)}
                    className="w-full rounded border border-slate-700 bg-[#070c17] px-2.5 py-2 text-xs font-mono-num"
                  />
                </div>
                <div>
                  <label htmlFor="arc_q2" className="mb-1 block text-xs text-slate-400">
                    Quantity Q2
                  </label>
                  <input
                    id="arc_q2"
                    type="text"
                    value={arcQ2}
                    onChange={(e) => setArcQ2(e.target.value)}
                    className="w-full rounded border border-slate-700 bg-[#070c17] px-2.5 py-2 text-xs font-mono-num"
                  />
                </div>
              </div>
            </div>

            {demandResult && (
              <div className="space-y-6">
                {!demandResult.availability.elasticity_available && (
                  <div className="rounded-lg border border-amber-500/40 bg-amber-950/30 p-4 text-xs text-amber-200">
                    <strong>Log-Log Demand Elasticity Unavailable:</strong>{" "}
                    {demandResult.availability.reason}
                  </div>
                )}

                {demandResult.log_log_result?.is_synthetic && (
                  <div className="rounded-lg border border-violet-500/40 bg-violet-950/30 p-3 text-xs text-violet-200">
                    <strong>Synthetic Demo Dataset Notice:</strong>{" "}
                    {demandResult.log_log_result.source} ({demandResult.log_log_result.observation_period}).{" "}
                    {demandResult.log_log_result.causal_disclaimer}
                  </div>
                )}

                <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                  <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-4">
                    <p className="text-xs text-slate-400">Arc Elasticity</p>
                    <p className="mt-1 font-mono-num text-lg font-semibold text-blue-300">
                      {demandResult.arc_result?.arc_elasticity ?? "N/A"}
                    </p>
                    <p className="text-xs text-slate-400">
                      {demandResult.arc_result?.interpretation ?? ""}
                    </p>
                  </div>
                  <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-4">
                    <p className="text-xs text-slate-400">Log-Log Beta (OLS)</p>
                    <p className="mt-1 font-mono-num text-lg font-semibold text-violet-300">
                      {demandResult.log_log_result
                        ? demandResult.log_log_result.elasticity_beta.toFixed(6)
                        : "Unavailable"}
                    </p>
                    <p className="text-xs text-slate-400">
                      {demandResult.log_log_result
                        ? `SE: ${demandResult.log_log_result.standard_error.toFixed(6)}`
                        : "Supply >= 5 observations"}
                    </p>
                  </div>
                  <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-4">
                    <p className="text-xs text-slate-400">95% Confidence Interval</p>
                    <p className="mt-1 font-mono-num text-sm font-semibold text-slate-100">
                      {demandResult.log_log_result
                        ? `[${demandResult.log_log_result.confidence_interval[0].toFixed(4)}, ${demandResult.log_log_result.confidence_interval[1].toFixed(4)}]`
                        : "Unavailable"}
                    </p>
                  </div>
                  <div className="rounded-lg border border-slate-800 bg-[#0b1324] p-4">
                    <p className="text-xs text-slate-400">Fit Diagnostics</p>
                    <p className="mt-1 font-mono-num text-sm font-semibold text-emerald-300">
                      {demandResult.log_log_result
                        ? `R²=${demandResult.log_log_result.diagnostics.r_squared.toFixed(4)}`
                        : "Unavailable"}
                    </p>
                    <p className="text-xs text-slate-400">
                      {demandResult.validation_result
                        ? `Holdout MAPE: ${(demandResult.validation_result.out_of_sample_mape_q * 100).toFixed(2)}%`
                        : ""}
                    </p>
                  </div>
                </div>

                {demandDataset && demandResult.log_log_result && (
                  <DataChart
                    title="Observed Price-Quantity & Backend Holdout Predictions"
                    xLabel="Price"
                    yLabel="Quantity"
                    series={[
                      {
                        name: "Observed",
                        color: "#3b82f6",
                        mode: "scatter",
                        points: demandDataset.observations.map((o) => ({
                          x: Number(o.price),
                          y: Number(o.quantity),
                        })),
                      },
                      ...(demandResult.validation_result
                        ? [
                            {
                              name: "Holdout Predicted (Backend OLS)",
                              color: "#8b5cf6",
                              points: demandResult.validation_result.predicted_quantities.map(
                                (qPred, idx) => {
                                  const offset = demandResult.validation_result!.train_size;
                                  const obs = demandDataset.observations[offset + idx];
                                  return {
                                    x: Number(obs?.price ?? 0),
                                    y: qPred,
                                  };
                                }
                              ),
                            },
                          ]
                        : []),
                    ]}
                  />
                )}
              </div>
            )}
          </section>
        )}
      </main>
    </div>
  );
}

export default App;
