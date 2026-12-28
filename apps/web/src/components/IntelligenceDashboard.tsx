"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  CheckCircle2,
  Info,
  Play,
  Pause,
  RotateCcw,
  RefreshCw,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import {
  BackgroundDiscoveryRun,
  IntelligenceTelemetry,
  ScoringVersion,
  StrategyVersion,
  VerificationQueueItem,
  adaptDiscoveryStrategy,
  calibrateScoringVersion,
  controlDiscoveryRun,
  fetchDiscoveryRuns,
  fetchIntelligenceTelemetry,
  fetchScoringVersions,
  fetchStrategies,
  fetchVerificationQueue,
  resolveVerificationItem,
  rollbackDiscoveryStrategy,
  rollbackScoringVersion,
} from "../lib/api";

interface IntelligenceDashboardProps {
  canAdmin?: boolean;
  onNotify?: (msg: string) => void;
}

export const IntelligenceDashboard: React.FC<IntelligenceDashboardProps> = ({
  canAdmin = false,
  onNotify,
}) => {
  const [telemetry, setTelemetry] = useState<IntelligenceTelemetry | null>(null);
  const [queueItems, setQueueItems] = useState<VerificationQueueItem[]>([]);
  const [queueFilter, setQueueFilter] = useState<string>("pending");
  const [queuePage, setQueuePage] = useState(1);
  const QUEUE_PAGE_SIZE = 10;
  const [runs, setRuns] = useState<BackgroundDiscoveryRun[]>([]);
  const [strategies, setStrategies] = useState<StrategyVersion[]>([]);
  const [scoringVersions, setScoringVersions] = useState<ScoringVersion[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const loadSeqRef = React.useRef(0);

  const loadAll = useCallback(async () => {
    const seq = ++loadSeqRef.current;
    setLoading(true);
    setErrorMsg(null);
    try {
      const [tel, q, r, strats, scores] = await Promise.all([
        fetchIntelligenceTelemetry(),
        fetchVerificationQueue(queueFilter),
        fetchDiscoveryRuns().catch(() => []),
        fetchStrategies().catch(() => []),
        fetchScoringVersions().catch(() => []),
      ]);
      if (seq !== loadSeqRef.current) return;
      setTelemetry(tel);
      setQueueItems(q);
      setRuns(r);
      setStrategies(strats);
      setScoringVersions(scores);
    } catch (err: unknown) {
      if (seq !== loadSeqRef.current) return;
      setErrorMsg(err instanceof Error ? err.message : "Failed to load intelligence telemetry");
    } finally {
      if (seq === loadSeqRef.current) {
        setLoading(false);
      }
    }
  }, [queueFilter]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const handleResolveQueue = async (itemId: string, unresolvedReason?: string) => {
    setBusyId(itemId);
    try {
      await resolveVerificationItem(itemId, unresolvedReason);
      onNotify?.(unresolvedReason ? "Marked unresolved" : "Verification check completed");
      await loadAll();
    } catch (err: unknown) {
      onNotify?.(err instanceof Error ? err.message : "Queue action failed");
    } finally {
      setBusyId(null);
    }
  };

  const handleRunAction = async (
    runId: string,
    action: "pause" | "cancel" | "resume" | "retry"
  ) => {
    setBusyId(runId);
    try {
      await controlDiscoveryRun(runId, action);
      onNotify?.(`Discovery run ${action} requested`);
      await loadAll();
    } catch (err: unknown) {
      onNotify?.(err instanceof Error ? err.message : "Run action failed");
    } finally {
      setBusyId(null);
    }
  };

  const handleAdaptStrategy = async () => {
    setBusyId("adapt-strat");
    try {
      const created = await adaptDiscoveryStrategy();
      onNotify?.(`Strategy ${created.version_tag} active`);
      await loadAll();
    } catch (err: unknown) {
      onNotify?.(err instanceof Error ? err.message : "Could not adapt strategy");
    } finally {
      setBusyId(null);
    }
  };

  const handleRollbackStrategy = async (tag: string) => {
    setBusyId(`rb-s-${tag}`);
    try {
      await rollbackDiscoveryStrategy(tag);
      onNotify?.(`Rolled back strategy to ${tag}`);
      await loadAll();
    } catch (err: unknown) {
      onNotify?.(err instanceof Error ? err.message : "Rollback failed");
    } finally {
      setBusyId(null);
    }
  };

  const handleCalibrateScoring = async () => {
    setBusyId("cal-score");
    try {
      const created = await calibrateScoringVersion();
      onNotify?.(`Scoring weights ${created.version_tag} active`);
      await loadAll();
    } catch (err: unknown) {
      onNotify?.(err instanceof Error ? err.message : "Calibration failed");
    } finally {
      setBusyId(null);
    }
  };

  const handleRollbackScoring = async (tag: string) => {
    setBusyId(`rb-w-${tag}`);
    try {
      await rollbackScoringVersion(tag);
      onNotify?.(`Rolled back scoring weights to ${tag}`);
      await loadAll();
    } catch (err: unknown) {
      onNotify?.(err instanceof Error ? err.message : "Scoring rollback failed");
    } finally {
      setBusyId(null);
    }
  };

  const pct = (v: number | undefined | null) => `${Math.round((v || 0) * 100)}%`;
  const formatDuration = (ms: number | undefined | null) => {
    if (!ms || ms <= 0) return "—";
    if (ms >= 1000) return `${(ms / 1000).toFixed(1)} s`;
    return `${Math.round(ms)} ms`;
  };
  const queueTotalPages = Math.max(1, Math.ceil(queueItems.length / QUEUE_PAGE_SIZE));
  const safeQueuePage = Math.min(queuePage, queueTotalPages);
  const pagedQueueItems = queueItems.slice(
    (safeQueuePage - 1) * QUEUE_PAGE_SIZE,
    safeQueuePage * QUEUE_PAGE_SIZE
  );

  return (
    <div className="space-y-6 max-w-6xl">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-base font-semibold text-zinc-900">
            Adaptive Intelligence &amp; Verification Telemetry
          </h1>
          <p className="text-xs text-zinc-500 mt-0.5 inline-flex items-center gap-1 flex-wrap">
            <span>
              Source bandit posteriors, confidence-gated RCM discovery yield, token efficiency, and
              verification queue.
            </span>
            <span
              title="Source bandit posteriors track how reliably each data source (CMS NPPES, Google Maps, clinic sites, search engines) returns verified lead data so LeadX automatically prioritizes the best-performing sources."
              className="inline-flex cursor-help text-zinc-400 hover:text-zinc-700"
            >
              <Info className="h-3.5 w-3.5" />
            </span>
          </p>
        </div>
        <button
          type="button"
          onClick={loadAll}
          disabled={loading}
          className="inline-flex items-center space-x-1.5 rounded-md border border-zinc-200 bg-white px-3 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          <span>Refresh</span>
        </button>
      </div>

      {errorMsg && (
        <div className="rounded-md border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-800">
          {errorMsg}
        </div>
      )}

      {/* Primary KPI Grid */}
      {telemetry && (
        <>
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            <div className="rounded-lg border border-zinc-200 bg-white p-4">
              <div className="text-[11px] font-medium text-zinc-500">Discovered practices</div>
              <div className="mt-1 text-2xl font-semibold text-zinc-900 tabular-nums">
                {telemetry.total_discovered_practices}
              </div>
              <div className="mt-1 text-[11px] text-zinc-500">
                Duplicate rate {pct(telemetry.duplicate_rate)}
              </div>
            </div>
            <div className="rounded-lg border border-zinc-200 bg-white p-4">
              <div className="text-[11px] font-medium text-zinc-500">
                Verified independent
              </div>
              <div className="mt-1 text-2xl font-semibold text-emerald-700 tabular-nums">
                {telemetry.verified_independent_practices}
              </div>
              <div className="mt-1 text-[11px] text-zinc-500">
                Verification rate {pct(telemetry.verification_success_rate)}
              </div>
            </div>
            <div className="rounded-lg border border-zinc-200 bg-white p-4">
              <div className="text-[11px] font-medium text-zinc-500">
                High-priority RCM targets
              </div>
              <div className="mt-1 text-2xl font-semibold text-zinc-900 tabular-nums">
                {telemetry.high_priority_rcm_opportunities}
              </div>
              <div className="mt-1 text-[11px] text-zinc-500">
                Identity gate &ge; {telemetry.identity_gate_threshold}
              </div>
            </div>
            <div className="rounded-lg border border-zinc-200 bg-white p-4">
              <div className="text-[11px] font-medium text-zinc-500">
                Awaiting verification
              </div>
              <div className="mt-1 text-2xl font-semibold text-amber-700 tabular-nums">
                {telemetry.leads_awaiting_verification}
              </div>
              <div className="mt-1 text-[11px] text-zinc-500 inline-flex items-center gap-1">
                <span>FP identity rate {pct(telemetry.false_positive_rate)}</span>
                <span
                  title="False-positive identity rate: share of operator-reviewed leads marked as the wrong clinic, wrong provider link, or a corporate chain instead of an independent practice."
                  className="inline-flex cursor-help text-zinc-400 hover:text-zinc-700"
                >
                  <Info className="h-3 w-3" />
                </span>
              </div>
            </div>
          </div>

          {/* Token Efficiency & Conversion Separation Row */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="rounded-lg border border-zinc-200 bg-white p-4 space-y-2.5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-zinc-900">
                  Discovery Cost &amp; AI Token Usage
                </span>
                <span className="text-[11px] text-zinc-500 tabular-nums">
                  {telemetry.ai_token_usage?.runs_count ?? 0} recorded run(s)
                </span>
              </div>
              <div className="grid grid-cols-3 gap-3 text-xs pt-1">
                <div>
                  <div className="text-[11px] text-zinc-500">Total tokens</div>
                  <div className="font-semibold text-zinc-900 tabular-nums">
                    {(telemetry.ai_token_usage?.total_tokens ?? 0).toLocaleString()}
                  </div>
                </div>
                <div>
                  <div className="text-[11px] text-zinc-500">Est. LLM spend</div>
                  <div className="font-semibold text-zinc-900 tabular-nums">
                    ${(telemetry.discovery_cost_usd ?? 0).toFixed(4)}
                  </div>
                </div>
                <div>
                  <div className="text-[11px] text-zinc-500">Avg time / qualified</div>
                  <div className="font-semibold text-zinc-900 tabular-nums">
                    {formatDuration(telemetry.average_time_per_qualified_lead_ms)}
                  </div>
                </div>
              </div>
            </div>

            <div className="rounded-lg border border-zinc-200 bg-white p-4 space-y-2.5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-zinc-900">
                  Outreach &amp; Conversion Feedback
                </span>
                <span className="text-[11px] text-zinc-500 tabular-nums">
                  {telemetry.conversion_feedback.total_events} total event(s)
                </span>
              </div>
              <div className="grid grid-cols-3 gap-3 text-xs pt-1">
                <div>
                  <div className="text-[11px] text-zinc-500">Interested leads</div>
                  <div className="font-semibold text-zinc-900 tabular-nums">
                    {telemetry.conversion_feedback.interested}
                  </div>
                </div>
                <div>
                  <div className="text-[11px] text-zinc-500">Converted customers</div>
                  <div className="font-semibold text-emerald-700 tabular-nums">
                    {telemetry.conversion_feedback.converted_customer}
                  </div>
                </div>
                <div>
                  <div className="text-[11px] text-zinc-500">Active models</div>
                  <div className="font-mono text-[11px] text-zinc-700 break-words leading-snug">
                    {telemetry.active_strategy_version}
                    <span className="text-zinc-400"> / </span>
                    {telemetry.active_scoring_version}
                  </div>
                </div>
              </div>
            </div>
          </div>

          {/* Source Reliability Leaderboard */}
          <div className="rounded-lg border border-zinc-200 bg-white overflow-hidden">
            <div className="px-4 py-3 border-b border-zinc-200 flex items-center justify-between">
              <div className="flex items-center space-x-2">
                <ShieldCheck className="h-4 w-4 text-zinc-600" />
                <span className="text-xs font-semibold text-zinc-900">
                  Contextual Bandit Source Reliability
                </span>
              </div>
              <span className="text-[11px] text-zinc-500">
                Updated dynamically from discovery yield &amp; outreach verification
              </span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-zinc-50 text-[11px] text-zinc-500 border-b border-zinc-200">
                  <tr>
                    <th className="px-4 py-2 font-medium">Source</th>
                    <th className="px-4 py-2 font-medium">Reliability</th>
                    <th className="px-4 py-2 font-medium">
                      <span
                        title="Alpha counts verified/useful observations; Beta counts failures or low-yield responses. Reliability = Alpha / (Alpha + Beta)."
                        className="inline-flex items-center gap-1 cursor-help"
                      >
                        <span>Alpha / Beta</span>
                        <Info className="h-3 w-3 text-zinc-400" />
                      </span>
                    </th>
                    <th className="px-4 py-2 font-medium">Avg latency</th>
                    <th className="px-4 py-2 font-medium">Health</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-zinc-100">
                  {telemetry.source_reliability.map((src) => (
                    <tr key={src.name} className="hover:bg-zinc-50/70">
                      <td className="px-4 py-2 font-medium text-zinc-900">{src.name}</td>
                      <td className="px-4 py-2 tabular-nums font-semibold text-zinc-800">
                        {Math.round(src.reliability * 100)}%
                      </td>
                      <td className="px-4 py-2 tabular-nums text-zinc-600">
                        {src.alpha_success} / {src.beta_failure}
                      </td>
                      <td className="px-4 py-2 tabular-nums text-zinc-600">
                        {src.avg_latency_ms && src.avg_latency_ms > 0 ? (
                          formatDuration(src.avg_latency_ms)
                        ) : (
                          <span
                            title="Latency is populated automatically after live discovery runs record timing for this source."
                            className="text-zinc-400 cursor-help"
                          >
                            Pending
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-2">
                        <span
                          className={`inline-flex rounded px-1.5 py-0.5 text-[10px] font-medium ${
                            src.health_status === "healthy"
                              ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                              : src.health_status === "degraded"
                                ? "bg-amber-50 text-amber-700 border border-amber-200"
                                : "bg-rose-50 text-rose-700 border border-rose-200"
                          }`}
                        >
                          {src.health_status}
                        </span>
                      </td>
                    </tr>
                  ))}
                  {telemetry.source_reliability.length === 0 && (
                    <tr>
                      <td colSpan={5} className="px-4 py-4 text-center text-zinc-400">
                        No source observations persisted yet. Run discovery to populate posteriors.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>

          {/* Lead Quality by Specialty & Geography */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="rounded-lg border border-zinc-200 bg-white overflow-hidden">
              <div className="px-4 py-2.5 border-b border-zinc-200 text-xs font-semibold text-zinc-900">
                Lead Quality by Specialty
              </div>
              <table className="w-full text-left text-xs">
                <thead className="bg-zinc-50 text-[11px] text-zinc-500 border-b border-zinc-200">
                  <tr>
                    <th className="px-4 py-2 font-medium">Specialty</th>
                    <th className="px-4 py-2 font-medium">Leads</th>
                    <th className="px-4 py-2 font-medium">Avg ID</th>
                    <th className="px-4 py-2 font-medium">Avg RCM</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-zinc-100">
                  {(telemetry.lead_quality_by_specialty || []).map((row) => (
                    <tr key={row.specialty}>
                      <td className="px-4 py-2 font-medium text-zinc-900">{row.specialty}</td>
                      <td className="px-4 py-2 tabular-nums text-zinc-600">{row.count}</td>
                      <td className="px-4 py-2 tabular-nums text-zinc-700">
                        {row.avg_identity_confidence}
                      </td>
                      <td className="px-4 py-2 tabular-nums font-semibold text-zinc-900">
                        {row.avg_rcm_score}
                      </td>
                    </tr>
                  ))}
                  {(telemetry.lead_quality_by_specialty || []).length === 0 && (
                    <tr>
                      <td colSpan={4} className="px-4 py-4 text-center text-zinc-400">
                        No specialty breakdown recorded yet.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>

            <div className="rounded-lg border border-zinc-200 bg-white overflow-hidden">
              <div className="px-4 py-2.5 border-b border-zinc-200 text-xs font-semibold text-zinc-900">
                Lead Quality by State / Region
              </div>
              <table className="w-full text-left text-xs">
                <thead className="bg-zinc-50 text-[11px] text-zinc-500 border-b border-zinc-200">
                  <tr>
                    <th className="px-4 py-2 font-medium">State</th>
                    <th className="px-4 py-2 font-medium">Leads</th>
                    <th className="px-4 py-2 font-medium">Avg RCM Score</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-zinc-100">
                  {(telemetry.lead_quality_by_geography || []).map((row) => (
                    <tr key={row.state}>
                      <td className="px-4 py-2 font-mono font-medium text-zinc-900">{row.state}</td>
                      <td className="px-4 py-2 tabular-nums text-zinc-600">{row.count}</td>
                      <td className="px-4 py-2 tabular-nums font-semibold text-zinc-900">
                        {row.avg_rcm_score}
                      </td>
                    </tr>
                  ))}
                  {(telemetry.lead_quality_by_geography || []).length === 0 && (
                    <tr>
                      <td colSpan={3} className="px-4 py-4 text-center text-zinc-400">
                        No geographic breakdown recorded yet.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}

      {/* Intelligent Verification Queue */}
      <div className="rounded-lg border border-zinc-200 bg-white overflow-hidden">
        <div className="px-4 py-3 border-b border-zinc-200 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center space-x-2">
            <Activity className="h-4 w-4 text-zinc-600" />
            <span className="text-xs font-semibold text-zinc-900">
              Prioritized Verification Queue ({queueItems.length})
            </span>
          </div>
          <div className="flex items-center space-x-1.5 text-[11px]">
            {["pending", "resolved", "unresolved", "all"].map((st) => (
              <button
                key={st}
                type="button"
                onClick={() => {
                  setQueueFilter(st);
                  setQueuePage(1);
                }}
                className={`rounded px-2 py-1 capitalize border ${
                  queueFilter === st
                    ? "bg-zinc-900 text-white border-zinc-900"
                    : "bg-white text-zinc-600 border-zinc-200 hover:bg-zinc-50"
                }`}
              >
                {st}
              </button>
            ))}
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-zinc-50 text-[11px] text-zinc-500 border-b border-zinc-200">
              <tr>
                <th className="px-4 py-2 font-medium">Practice</th>
                <th className="px-4 py-2 font-medium">Gap</th>
                <th className="px-4 py-2 font-medium">Priority</th>
                <th className="px-4 py-2 font-medium">Recommended next action</th>
                <th className="px-4 py-2 font-medium">Status</th>
                <th className="px-4 py-2 font-medium text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-100">
              {pagedQueueItems.map((item) => (
                <tr key={item.id} className="hover:bg-zinc-50/70">
                  <td className="px-4 py-2 font-medium text-zinc-900">
                    {item.practice_name || item.subject_id.slice(0, 8)}
                  </td>
                  <td className="px-4 py-2 text-zinc-700">
                    <span className="font-mono text-[11px]">{item.field_name}</span>
                    <div className="text-[10px] text-zinc-500">{item.issue_category}</div>
                  </td>
                  <td className="px-4 py-2 tabular-nums font-semibold text-zinc-900">
                    {Math.round(item.priority_score)}
                  </td>
                  <td
                    title={item.resolution_note || item.recommended_action || undefined}
                    className="px-4 py-2 text-zinc-600 min-w-[200px] max-w-sm whitespace-normal break-words leading-snug align-top"
                  >
                    <div className="line-clamp-2">
                      {item.resolution_note || item.recommended_action}
                    </div>
                  </td>
                  <td className="px-4 py-2 capitalize text-zinc-700">{item.status}</td>
                  <td className="px-4 py-2 text-right space-x-1.5 whitespace-nowrap">
                    {item.status === "pending" && (
                      <>
                        <button
                          type="button"
                          disabled={busyId === item.id}
                          onClick={() => handleResolveQueue(item.id)}
                          className="rounded border border-zinc-300 bg-white px-2 py-1 text-[11px] font-medium text-zinc-800 hover:bg-zinc-50 disabled:opacity-50"
                        >
                          Verify next
                        </button>
                        <button
                          type="button"
                          disabled={busyId === item.id}
                          onClick={() =>
                            handleResolveQueue(item.id, "Marked unresolved after operator triage")
                          }
                          className="rounded border border-zinc-200 px-2 py-1 text-[11px] text-zinc-500 hover:text-zinc-800"
                        >
                          Unresolved
                        </button>
                      </>
                    )}
                  </td>
                </tr>
              ))}
              {queueItems.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-4 py-6 text-center text-zinc-400">
                    No {queueFilter === "all" ? "" : queueFilter} items in the verification queue.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        {queueTotalPages > 1 && (
          <div className="flex items-center justify-between border-t border-zinc-200 bg-zinc-50 px-4 py-2 text-xs text-zinc-600">
            <span className="tabular-nums">
              Page {safeQueuePage} of {queueTotalPages} ({queueItems.length} items)
            </span>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                disabled={safeQueuePage <= 1}
                onClick={() => setQueuePage((p) => Math.max(1, p - 1))}
                className="rounded border border-zinc-200 bg-white px-2.5 py-1 text-[11px] font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-40"
              >
                Previous
              </button>
              <button
                type="button"
                disabled={safeQueuePage >= queueTotalPages}
                onClick={() => setQueuePage((p) => Math.min(queueTotalPages, p + 1))}
                className="rounded border border-zinc-200 bg-white px-2.5 py-1 text-[11px] font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-40"
              >
                Next
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Strategy & Scoring Version Control */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="rounded-lg border border-zinc-200 bg-white p-4 space-y-3">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-zinc-900">Strategy Versions</span>
            {canAdmin && (
              <button
                type="button"
                disabled={busyId === "adapt-strat"}
                onClick={handleAdaptStrategy}
                className="rounded border border-zinc-200 px-2.5 py-1 text-[11px] font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-50"
              >
                Evaluate &amp; adapt
              </button>
            )}
          </div>
          <div className="space-y-2 text-xs">
            {strategies.map((s) => (
              <div
                key={s.id}
                className="flex items-center justify-between rounded border border-zinc-100 bg-zinc-50/70 px-3 py-2"
              >
                <div>
                  <div className="font-mono text-[11px] font-medium text-zinc-900">
                    {s.version_tag}{" "}
                    {s.is_active && (
                      <span className="ml-1 rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] text-emerald-800">
                        active
                      </span>
                    )}
                  </div>
                  <div className="text-[11px] text-zinc-500">{s.description}</div>
                </div>
                {canAdmin && !s.is_active && (
                  <button
                    type="button"
                    onClick={() => handleRollbackStrategy(s.version_tag)}
                    className="inline-flex items-center space-x-1 rounded border border-zinc-200 bg-white px-2 py-1 text-[11px] text-zinc-700 hover:bg-zinc-50"
                  >
                    <RotateCcw className="h-3 w-3" />
                    <span>Rollback</span>
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>

        <div className="rounded-lg border border-zinc-200 bg-white p-4 space-y-3">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-zinc-900">
              5-Axis Scoring Weight Versions
            </span>
            {canAdmin && (
              <button
                type="button"
                disabled={busyId === "cal-score"}
                onClick={handleCalibrateScoring}
                className="rounded border border-zinc-200 px-2.5 py-1 text-[11px] font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-50"
              >
                Calibrate weights
              </button>
            )}
          </div>
          <div className="space-y-2 text-xs">
            {scoringVersions.map((v) => (
              <div
                key={v.id}
                className="flex items-center justify-between rounded border border-zinc-100 bg-zinc-50/70 px-3 py-2"
              >
                <div>
                  <div className="font-mono text-[11px] font-medium text-zinc-900">
                    {v.version_tag}{" "}
                    {v.is_active && (
                      <span className="ml-1 rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] text-emerald-800">
                        active
                      </span>
                    )}
                  </div>
                  <div className="text-[11px] text-zinc-500">
                    Gate &ge; {v.identity_gate_threshold} &middot; {v.calibration_notes}
                  </div>
                </div>
                {canAdmin && !v.is_active && (
                  <button
                    type="button"
                    onClick={() => handleRollbackScoring(v.version_tag)}
                    className="inline-flex items-center space-x-1 rounded border border-zinc-200 bg-white px-2 py-1 text-[11px] text-zinc-700 hover:bg-zinc-50"
                  >
                    <RotateCcw className="h-3 w-3" />
                    <span>Rollback</span>
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Persistent Background Discovery Runs */}
      <div className="rounded-lg border border-zinc-200 bg-white overflow-hidden">
        <div className="px-4 py-3 border-b border-zinc-200 flex items-center justify-between">
          <span className="text-xs font-semibold text-zinc-900">
            Resumable Background Discovery Runs ({runs.length})
          </span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-zinc-50 text-[11px] text-zinc-500 border-b border-zinc-200">
              <tr>
                <th className="px-4 py-2 font-medium">Query</th>
                <th className="px-4 py-2 font-medium">Status</th>
                <th className="px-4 py-2 font-medium">Yield</th>
                <th className="px-4 py-2 font-medium">Tokens / Cost</th>
                <th className="px-4 py-2 font-medium text-right">Controls</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-100">
              {runs.map((run) => (
                <tr key={run.id} className="hover:bg-zinc-50/70">
                  <td className="px-4 py-2 font-medium text-zinc-900">
                    {run.query_summary}
                    <div className="text-[10px] text-zinc-400 font-mono">
                      {run.strategy_version_tag}
                    </div>
                  </td>
                  <td className="px-4 py-2 capitalize">
                    <span className="inline-flex items-center space-x-1">
                      {run.status === "succeeded" ? (
                        <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                      ) : run.status === "failed" || run.status === "cancelled" ? (
                        <XCircle className="h-3.5 w-3.5 text-rose-500" />
                      ) : null}
                      <span>{run.status}</span>
                    </span>
                  </td>
                  <td className="px-4 py-2 tabular-nums text-zinc-700">
                    {run.leads_found} leads ({run.verified_independent_count} indep)
                  </td>
                  <td className="px-4 py-2 tabular-nums text-zinc-600">
                    {(run.prompt_tokens + run.completion_tokens).toLocaleString()} tok / $
                    {run.estimated_cost_usd.toFixed(4)}
                  </td>
                  <td className="px-4 py-2 text-right space-x-1.5">
                    {(run.status === "running" || run.status === "queued") && (
                      <>
                        <button
                          type="button"
                          onClick={() => handleRunAction(run.id, "pause")}
                          className="inline-flex items-center space-x-1 rounded border border-zinc-200 px-2 py-1 text-[11px] text-zinc-700 hover:bg-zinc-50"
                        >
                          <Pause className="h-3 w-3" />
                          <span>Pause</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => handleRunAction(run.id, "cancel")}
                          className="rounded border border-rose-200 px-2 py-1 text-[11px] text-rose-700 hover:bg-rose-50"
                        >
                          Cancel
                        </button>
                      </>
                    )}
                    {(run.status === "paused" ||
                      run.status === "failed" ||
                      run.status === "cancelled") && (
                      <button
                        type="button"
                        onClick={() => handleRunAction(run.id, "resume")}
                        className="inline-flex items-center space-x-1 rounded border border-zinc-300 bg-white px-2 py-1 text-[11px] text-zinc-800 hover:bg-zinc-50"
                      >
                        <Play className="h-3 w-3" />
                        <span>Resume</span>
                      </button>
                    )}
                  </td>
                </tr>
              ))}
              {runs.length === 0 && (
                <tr>
                  <td colSpan={5} className="px-4 py-5 text-center text-zinc-400">
                    No persisted background runs recorded yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
