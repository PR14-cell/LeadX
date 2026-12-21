"use client";

import React, { useEffect, useState } from "react";
import { X, RefreshCw, CheckCircle2, AlertCircle, Lock, HelpCircle, Trash2, ShieldCheck, Key } from "lucide-react";
import {
  SecretsStatus,
  VerifySecretResponse,
  exportVaultRecovery,
  fetchSecretsStatus,
  resetOutboundCircuitBreakers,
  restoreVaultRecovery,
  savePrivateSecrets,
  verifyProviderSecret,
} from "../lib/api";

interface ApiConnectionsModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSaved: (nextStatus: SecretsStatus) => void;
}

const DEFAULT_CMS_NPPES_URL = "https://npiregistry.cms.hhs.gov/api/";

export const ApiConnectionsModal: React.FC<ApiConnectionsModalProps> = ({
  isOpen,
  onClose,
  onSaved,
}) => {
  const [status, setStatus] = useState<SecretsStatus | null>(null);
  const [loadingStatus, setLoadingStatus] = useState(false);

  // Ephemeral input buffers — cleared immediately upon save so keys do not stay in React memory
  const [cmsUrlInput, setCmsUrlInput] = useState("");
  const [cmsKeyInput, setCmsKeyInput] = useState("");
  const [gmapsInput, setGmapsInput] = useState("");
  const [geminiInput, setGeminiInput] = useState("");
  const [geminiModel, setGeminiModel] = useState("gemini-2.5-flash");
  const [openaiInput, setOpenaiInput] = useState("");
  const [openaiModel, setOpenaiModel] = useState("gpt-4o-mini");
  const [openaiBaseUrl, setOpenaiBaseUrl] = useState("https://api.openai.com/v1");
  const [aiProvider, setAiProvider] = useState<"auto" | "gemini" | "openai" | "heuristic">("auto");
  const [apiConc, setApiConc] = useState(2);
  const [webConc, setWebConc] = useState(1);
  const [minDelayMs, setMinDelayMs] = useState(350);
  const [jitterMs, setJitterMs] = useState(250);
  const [maxRetries, setMaxRetries] = useState(2);
  const [circuitFailures, setCircuitFailures] = useState(3);
  const [circuitCooldownSec, setCircuitCooldownSec] = useState(120);
  const [placesDailyQuota, setPlacesDailyQuota] = useState(500);
  const [rdapLookupEnabled, setRdapLookupEnabled] = useState(true);
  const [resettingBreakers, setResettingBreakers] = useState(false);

  const [showGuide, setShowGuide] = useState<Record<string, boolean>>({});
  const [testingProvider, setTestingProvider] = useState<string | null>(null);
  const [verifyResults, setVerifyResults] = useState<Record<string, VerifySecretResponse>>({});
  const [saving, setSaving] = useState(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [showRecovery, setShowRecovery] = useState(false);
  const [recoveryPassphrase, setRecoveryPassphrase] = useState("");
  const [recoveryBundleInput, setRecoveryBundleInput] = useState("");
  const [exportedBundle, setExportedBundle] = useState<string | null>(null);
  const [recoveryStatus, setRecoveryStatus] = useState<string | null>(null);
  const [recoveryBusy, setRecoveryBusy] = useState(false);

  const handleExportRecovery = async () => {
    if (recoveryPassphrase.trim().length < 12) {
      setErrorBanner("Recovery passphrase must be at least 12 characters.");
      return;
    }
    setRecoveryBusy(true);
    setErrorBanner(null);
    setRecoveryStatus(null);
    try {
      const res = await exportVaultRecovery(recoveryPassphrase.trim());
      setExportedBundle(JSON.stringify(res.bundle, null, 2));
      setRecoveryStatus(`Exported recovery bundle for key ${res.key_id}. Store it offline safely.`);
      setRecoveryPassphrase("");
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed to export recovery key.");
    } finally {
      setRecoveryBusy(false);
    }
  };

  const handleRestoreRecovery = async () => {
    const trimmedPass = recoveryPassphrase.trim();
    if (!recoveryBundleInput.trim() || !trimmedPass) {
      setErrorBanner("Provide both the JSON recovery bundle and passphrase.");
      return;
    }
    let parsedBundle: Record<string, unknown>;
    try {
      const parsed = JSON.parse(recoveryBundleInput.trim());
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        throw new Error("Recovery bundle must be a JSON object.");
      }
      parsedBundle = parsed as Record<string, unknown>;
    } catch (parseErr) {
      setErrorBanner(
        parseErr instanceof Error ? parseErr.message : "Recovery bundle must be valid JSON."
      );
      return;
    }
    setRecoveryBusy(true);
    setErrorBanner(null);
    setRecoveryStatus(null);
    try {
      const res = await restoreVaultRecovery(parsedBundle, trimmedPass);
      setRecoveryStatus(`Restored vault encryption key ${res.key_id}.`);
      setRecoveryBundleInput("");
      setRecoveryPassphrase("");
      await loadStatus();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed to restore recovery key.");
    } finally {
      setRecoveryBusy(false);
    }
  };

  const loadStatus = async () => {
    setLoadingStatus(true);
    setErrorBanner(null);
    try {
      const s = await fetchSecretsStatus();
      setStatus(s);
      setCmsUrlInput(s.cms_nppes.configured ? s.cms_nppes.base_url || DEFAULT_CMS_NPPES_URL : "");
      setAiProvider(s.ai_provider);
      setGeminiModel(s.gemini.model || "gemini-2.5-flash");
      setOpenaiModel(s.openai.model || "gpt-4o-mini");
      setOpenaiBaseUrl(s.openai.base_url || "https://api.openai.com/v1");
      if (s.outbound_safety) {
        setApiConc(s.outbound_safety.api_max_concurrency);
        setWebConc(s.outbound_safety.web_max_concurrency);
        setMinDelayMs(s.outbound_safety.min_delay_ms);
        setJitterMs(s.outbound_safety.jitter_ms);
        setMaxRetries(s.outbound_safety.max_retries);
        setCircuitFailures(s.outbound_safety.circuit_failures);
        setCircuitCooldownSec(s.outbound_safety.circuit_cooldown_sec);
        setPlacesDailyQuota(s.outbound_safety.google_places_daily_quota ?? 500);
        setRdapLookupEnabled(s.outbound_safety.rdap_lookup_enabled ?? true);
      }
    } catch (err) {
      setErrorBanner(
        err instanceof Error && err.message.trim()
          ? err.message
          : "Could not reach backend API to load key status."
      );
    } finally {
      setLoadingStatus(false);
    }
  };

  useEffect(() => {
    if (!isOpen) {
      setExportedBundle(null);
      setRecoveryPassphrase("");
      setRecoveryBundleInput("");
      setRecoveryStatus(null);
      setShowRecovery(false);
      return;
    }
    setCmsKeyInput("");
    setGmapsInput("");
    setGeminiInput("");
    setOpenaiInput("");
    setVerifyResults({});
    setErrorBanner(null);
    setExportedBundle(null);
    setRecoveryPassphrase("");
    setRecoveryBundleInput("");
    setRecoveryStatus(null);
    setShowRecovery(false);
    loadStatus();
  }, [isOpen]);

  if (!isOpen) return null;

  const sourceTag = (src?: "vault" | "env" | "none", hint?: string | null, fallback = "Configured") => {
    if (src === "vault") return hint ? `Saved privately (${hint})` : `Saved privately (${fallback})`;
    if (src === "env") return hint ? `From .env (${hint})` : `From .env (${fallback})`;
    return "Not set";
  };

  const handleTest = async (provider: "cms_nppes" | "google_maps" | "gemini" | "openai") => {
    setTestingProvider(provider);
    setErrorBanner(null);
    try {
      const result = await verifyProviderSecret({
        provider,
        api_key:
          provider === "cms_nppes"
            ? cmsKeyInput.trim() || undefined
            : provider === "google_maps"
              ? gmapsInput.trim() || undefined
              : provider === "gemini"
                ? geminiInput.trim() || undefined
                : openaiInput.trim() || undefined,
        model:
          provider === "gemini"
            ? geminiModel.trim() || undefined
            : provider === "openai"
              ? openaiModel.trim() || undefined
              : undefined,
        base_url:
          provider === "cms_nppes"
            ? cmsUrlInput.trim() || DEFAULT_CMS_NPPES_URL
            : provider === "openai"
              ? openaiBaseUrl.trim() || undefined
              : undefined,
      });
      setVerifyResults((prev) => ({ ...prev, [provider]: result }));
    } catch {
      setVerifyResults((prev) => ({
        ...prev,
        [provider]: {
          ok: false,
          provider,
          message: "Backend server did not respond to verification check.",
        },
      }));
    } finally {
      setTestingProvider(null);
    }
  };

  const handleClearSlot = async (slot: "cms_nppes" | "google_maps" | "gemini" | "openai") => {
    setErrorBanner(null);
    try {
      const updated = await savePrivateSecrets({
        clear_cms_npi: slot === "cms_nppes",
        clear_google_maps: slot === "google_maps",
        clear_gemini: slot === "gemini",
        clear_openai: slot === "openai",
      });
      setStatus(updated);
      if (slot === "cms_nppes") {
        setCmsUrlInput("");
        setCmsKeyInput("");
      }
      if (slot === "google_maps") setGmapsInput("");
      if (slot === "gemini") setGeminiInput("");
      if (slot === "openai") setOpenaiInput("");
      setVerifyResults((prev) => {
        const copy = { ...prev };
        delete copy[slot];
        return copy;
      });
      onSaved(updated);
    } catch {
      setErrorBanner("Failed to remove configuration from private vault.");
    }
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setErrorBanner(null);
    try {
      const trimmedCmsUrl = cmsUrlInput.trim();
      const updated = await savePrivateSecrets({
        cms_npi_url: trimmedCmsUrl || undefined,
        cms_npi_api_key: cmsKeyInput.trim() || undefined,
        cms_npi_enabled: trimmedCmsUrl ? true : undefined,
        google_maps_api_key: gmapsInput.trim() || undefined,
        gemini_api_key: geminiInput.trim() || undefined,
        gemini_model: geminiModel.trim() || "gemini-2.5-flash",
        openai_api_key: openaiInput.trim() || undefined,
        openai_model: openaiModel.trim() || "gpt-4o-mini",
        openai_base_url: openaiBaseUrl.trim() || "https://api.openai.com/v1",
        ai_provider: aiProvider,
        outbound_api_max_concurrency: apiConc,
        outbound_web_max_concurrency: webConc,
        outbound_min_delay_ms: minDelayMs,
        outbound_jitter_ms: jitterMs,
        outbound_max_retries: maxRetries,
        outbound_circuit_failures: circuitFailures,
        outbound_circuit_cooldown_sec: circuitCooldownSec,
        google_places_daily_quota: placesDailyQuota,
        rdap_lookup_enabled: rdapLookupEnabled,
      });
      // Wipe plaintext fields from browser state immediately after saving to vault
      setCmsKeyInput("");
      setGmapsInput("");
      setGeminiInput("");
      setOpenaiInput("");
      setStatus(updated);
      onSaved(updated);
      onClose();
    } catch {
      setErrorBanner("Failed to save keys into private server vault.");
    } finally {
      setSaving(false);
    }
  };

  const toggleGuide = (k: string) => setShowGuide((prev) => ({ ...prev, [k]: !prev[k] }));

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-zinc-900/40 p-4">
      <form
        onSubmit={handleSave}
        className="w-full max-w-xl rounded-lg border border-zinc-200 bg-white shadow-xl overflow-hidden flex flex-col"
      >
        {/* Header */}
        <div className="flex items-center justify-between border-b border-zinc-200 px-5 py-3.5">
          <div>
            <h2 className="text-sm font-semibold text-zinc-900">API Setup &amp; Private Keys</h2>
            <p className="text-xs text-zinc-500 mt-0.5 flex items-center space-x-1">
              <Lock className="h-3 w-3 text-zinc-400" />
              <span>Stored encrypted on your local server, never in browser memory.</span>
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close modal"
            className="rounded p-1 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Body */}
        <div className="p-5 space-y-4 max-h-[72vh] overflow-y-auto text-xs">
          {errorBanner && (
            <div className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-red-700">
              {errorBanner}
            </div>
          )}

          {/* Manual CMS NPPES Registry */}
          <div className="rounded-md border border-zinc-200 p-3.5 space-y-2.5">
            <div className="flex items-center justify-between">
              <div className="flex items-center space-x-2">
                <span className="font-medium text-zinc-900">CMS NPPES Registry API</span>
                <button
                  type="button"
                  onClick={() => toggleGuide("cms")}
                  className="inline-flex items-center space-x-1 text-[11px] text-zinc-500 hover:text-zinc-900 underline decoration-zinc-300 underline-offset-2"
                >
                  <HelpCircle className="h-3 w-3" />
                  <span>{showGuide.cms ? "Hide setup" : "Setup guide"}</span>
                </button>
              </div>
              <span
                className={`text-[11px] font-medium ${
                  status?.cms_nppes.configured ? "text-emerald-700" : "text-zinc-500"
                }`}
              >
                {sourceTag(
                  status?.cms_nppes.source,
                  status?.cms_nppes.masked_hint,
                  "v2.1 enabled"
                )}
              </span>
            </div>

            {showGuide.cms && (
              <ol className="list-decimal list-inside space-y-1 rounded bg-zinc-50 border border-zinc-200 p-2.5 text-[11px] text-zinc-600">
                <li>
                  Official CMS NPI Registry endpoint:{" "}
                  <code className="font-mono text-zinc-800">{DEFAULT_CMS_NPPES_URL}</code>
                </li>
                <li>
                  Click <strong className="text-zinc-800">Use v2.1 URL</strong> or enter a custom
                  CMS gateway endpoint and optional API key below.
                </li>
                <li>
                  Click <strong className="text-zinc-800">Test CMS</strong> then{" "}
                  <strong className="text-zinc-800">Save privately</strong> to enable US NPI lookups.
                </li>
              </ol>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-5 gap-2">
              <input
                type="url"
                placeholder={DEFAULT_CMS_NPPES_URL}
                value={cmsUrlInput}
                onChange={(e) => setCmsUrlInput(e.target.value)}
                className="sm:col-span-3 rounded-md border border-zinc-300 px-2.5 py-1.5 font-mono text-[11px] text-zinc-900 focus:border-zinc-900 focus:outline-none"
              />
              <input
                type="password"
                autoComplete="off"
                placeholder={
                  status?.cms_nppes.masked_hint
                    ? `Key (${status.cms_nppes.masked_hint})`
                    : "Optional API / proxy key"
                }
                value={cmsKeyInput}
                onChange={(e) => setCmsKeyInput(e.target.value)}
                className="sm:col-span-2 rounded-md border border-zinc-300 px-2.5 py-1.5 font-mono text-[11px] text-zinc-900 focus:border-zinc-900 focus:outline-none"
              />
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
              <button
                type="button"
                onClick={() => setCmsUrlInput(DEFAULT_CMS_NPPES_URL)}
                className="text-[11px] font-medium text-zinc-600 hover:text-zinc-900 underline decoration-zinc-300 underline-offset-2"
              >
                Use v2.1 URL
              </button>

              <div className="flex items-center space-x-2">
                <button
                  type="button"
                  disabled={testingProvider === "cms_nppes"}
                  onClick={() => handleTest("cms_nppes")}
                  className="rounded-md border border-zinc-200 bg-white px-2.5 py-1 text-[11px] font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-50"
                >
                  {testingProvider === "cms_nppes" ? "Testing..." : "Test CMS"}
                </button>
                {status?.cms_nppes.source === "vault" && (
                  <button
                    type="button"
                    onClick={() => handleClearSlot("cms_nppes")}
                    title="Disconnect CMS NPPES API"
                    className="rounded border border-zinc-200 p-1 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            </div>

            {verifyResults.cms_nppes && (
              <div
                className={`flex items-start space-x-1.5 text-[11px] ${
                  verifyResults.cms_nppes.ok ? "text-emerald-700" : "text-amber-700"
                }`}
              >
                {verifyResults.cms_nppes.ok ? (
                  <CheckCircle2 className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                ) : (
                  <AlertCircle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                )}
                <span>{verifyResults.cms_nppes.message}</span>
              </div>
            )}
          </div>

          {/* Google Maps Places API */}
          <div className="rounded-md border border-zinc-200 p-3.5 space-y-2.5">
            <div className="flex items-center justify-between">
              <div className="flex items-center space-x-2">
                <span className="font-medium text-zinc-900">Google Maps Places API</span>
                <button
                  type="button"
                  onClick={() => toggleGuide("gmaps")}
                  className="inline-flex items-center space-x-1 text-[11px] text-zinc-500 hover:text-zinc-900 underline decoration-zinc-300 underline-offset-2"
                >
                  <HelpCircle className="h-3 w-3" />
                  <span>{showGuide.gmaps ? "Hide setup" : "Setup guide"}</span>
                </button>
              </div>
              <span
                className={`text-[11px] font-medium ${
                  status?.google_maps.configured ? "text-emerald-700" : "text-zinc-500"
                }`}
              >
                {sourceTag(status?.google_maps.source, status?.google_maps.masked_hint)}
              </span>
            </div>

            {showGuide.gmaps && (
              <ol className="list-decimal list-inside space-y-1 rounded bg-zinc-50 border border-zinc-200 p-2.5 text-[11px] text-zinc-600">
                <li>
                  Open Google Cloud Console -&gt; APIs &amp; Services -&gt; enable{" "}
                  <strong className="text-zinc-800">Places API (New)</strong>.
                </li>
                <li>
                  Create an API key under Credentials (do not set HTTP referrer restrictions, as
                  lookups run from your local backend server).
                </li>
                <li>
                  Paste the key below and click <strong className="text-zinc-800">Test key</strong>{" "}
                  before saving.
                </li>
              </ol>
            )}

            <div className="flex items-center gap-2">
              <input
                type="password"
                autoComplete="off"
                placeholder={
                  status?.google_maps.configured
                    ? `Saved (${status.google_maps.masked_hint}) — paste new key to replace`
                    : "AIza... (Google Places API New key)"
                }
                value={gmapsInput}
                onChange={(e) => setGmapsInput(e.target.value)}
                className="flex-1 rounded-md border border-zinc-300 px-2.5 py-1.5 font-mono text-xs text-zinc-900 focus:border-zinc-900 focus:outline-none"
              />
              <button
                type="button"
                disabled={testingProvider === "google_maps"}
                onClick={() => handleTest("google_maps")}
                className="rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-[11px] font-medium text-zinc-700 hover:bg-zinc-50 whitespace-nowrap disabled:opacity-50"
              >
                {testingProvider === "google_maps" ? "Testing..." : "Test key"}
              </button>
              {status?.google_maps.source === "vault" && (
                <button
                  type="button"
                  onClick={() => handleClearSlot("google_maps")}
                  title="Remove saved Google Maps key"
                  className="rounded border border-zinc-200 p-1.5 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              )}
            </div>

            {verifyResults.google_maps && (
              <div
                className={`flex items-start space-x-1.5 text-[11px] ${
                  verifyResults.google_maps.ok ? "text-emerald-700" : "text-amber-700"
                }`}
              >
                {verifyResults.google_maps.ok ? (
                  <CheckCircle2 className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                ) : (
                  <AlertCircle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                )}
                <span>{verifyResults.google_maps.message}</span>
              </div>
            )}
          </div>

          {/* AI Verification Models */}
          <div className="rounded-md border border-zinc-200 p-3.5 space-y-3">
            <div className="flex items-center justify-between">
              <span className="font-medium text-zinc-900">AI Verification Model</span>
              <span className="text-[11px] text-zinc-600">
                Active:{" "}
                <strong className="text-zinc-900">
                  {status?.active_ai_model || "Rule-based check"}
                </strong>
              </span>
            </div>

            <div>
              <label className="block text-[11px] font-medium text-zinc-600 mb-1">
                Active provider mode
              </label>
              <select
                value={aiProvider}
                onChange={(e) => setAiProvider(e.target.value as any)}
                className="w-full rounded-md border border-zinc-300 bg-white px-2.5 py-1.5 text-xs focus:border-zinc-900 focus:outline-none"
              >
                <option value="auto">Auto (use connected Gemini or OpenAI key)</option>
                <option value="gemini">Google Gemini</option>
                <option value="openai">OpenAI / Compatible</option>
                <option value="heuristic">Rules only (no API calls)</option>
              </select>
            </div>

            {/* Gemini sub-card */}
            <div className="rounded border border-zinc-200 bg-zinc-50/70 p-3 space-y-2">
              <div className="flex items-center justify-between">
                <div className="flex items-center space-x-2">
                  <span className="font-medium text-zinc-800">Google Gemini</span>
                  <button
                    type="button"
                    onClick={() => toggleGuide("gemini")}
                    className="inline-flex items-center space-x-1 text-[11px] text-zinc-500 hover:text-zinc-900 underline decoration-zinc-300 underline-offset-2"
                  >
                    <HelpCircle className="h-3 w-3" />
                    <span>{showGuide.gemini ? "Hide setup" : "Setup guide"}</span>
                  </button>
                </div>
                <span
                  className={`text-[11px] font-medium ${
                    status?.gemini.configured ? "text-emerald-700" : "text-zinc-500"
                  }`}
                >
                  {sourceTag(status?.gemini.source, status?.gemini.masked_hint)}
                </span>
              </div>

              {showGuide.gemini && (
                <ol className="list-decimal list-inside space-y-1 rounded bg-white border border-zinc-200 p-2 text-[11px] text-zinc-600">
                  <li>Sign in to Google AI Studio (aistudio.google.com/apikey).</li>
                  <li>Click Create API key and copy the generated key (starts with AIza...).</li>
                  <li>Pick a model such as gemini-2.5-flash and click Test key.</li>
                </ol>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                <div className="sm:col-span-2 flex items-center gap-1.5">
                  <input
                    type="password"
                    autoComplete="off"
                    placeholder={
                      status?.gemini.configured
                        ? `Saved (${status.gemini.masked_hint}) — paste to replace`
                        : "AIza... (Gemini API key)"
                    }
                    value={geminiInput}
                    onChange={(e) => setGeminiInput(e.target.value)}
                    className="w-full rounded-md border border-zinc-300 bg-white px-2.5 py-1.5 font-mono text-xs text-zinc-900 focus:border-zinc-900 focus:outline-none"
                  />
                </div>
                <input
                  type="text"
                  placeholder="gemini-2.5-flash"
                  value={geminiModel}
                  onChange={(e) => setGeminiModel(e.target.value)}
                  className="rounded-md border border-zinc-300 bg-white px-2.5 py-1.5 font-mono text-xs text-zinc-900 focus:border-zinc-900 focus:outline-none"
                />
              </div>

              <div className="flex items-center justify-between pt-0.5">
                <div className="flex items-center space-x-2">
                  <button
                    type="button"
                    disabled={testingProvider === "gemini"}
                    onClick={() => handleTest("gemini")}
                    className="rounded border border-zinc-200 bg-white px-2 py-1 text-[11px] font-medium text-zinc-700 hover:bg-zinc-100 disabled:opacity-50"
                  >
                    {testingProvider === "gemini" ? "Testing..." : "Test Gemini"}
                  </button>
                  {status?.gemini.source === "vault" && (
                    <button
                      type="button"
                      onClick={() => handleClearSlot("gemini")}
                      className="inline-flex items-center space-x-1 text-[11px] text-zinc-500 hover:text-zinc-900"
                    >
                      <Trash2 className="h-3 w-3" />
                      <span>Remove</span>
                    </button>
                  )}
                </div>
              </div>

              {verifyResults.gemini && (
                <div
                  className={`flex items-start space-x-1.5 text-[11px] ${
                    verifyResults.gemini.ok ? "text-emerald-700" : "text-amber-700"
                  }`}
                >
                  {verifyResults.gemini.ok ? (
                    <CheckCircle2 className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                  ) : (
                    <AlertCircle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                  )}
                  <span>{verifyResults.gemini.message}</span>
                </div>
              )}
            </div>

            {/* OpenAI sub-card */}
            <div className="rounded border border-zinc-200 bg-zinc-50/70 p-3 space-y-2">
              <div className="flex items-center justify-between">
                <div className="flex items-center space-x-2">
                  <span className="font-medium text-zinc-800">OpenAI / Compatible API</span>
                  <button
                    type="button"
                    onClick={() => toggleGuide("openai")}
                    className="inline-flex items-center space-x-1 text-[11px] text-zinc-500 hover:text-zinc-900 underline decoration-zinc-300 underline-offset-2"
                  >
                    <HelpCircle className="h-3 w-3" />
                    <span>{showGuide.openai ? "Hide setup" : "Setup guide"}</span>
                  </button>
                </div>
                <span
                  className={`text-[11px] font-medium ${
                    status?.openai.configured ? "text-emerald-700" : "text-zinc-500"
                  }`}
                >
                  {sourceTag(status?.openai.source, status?.openai.masked_hint)}
                </span>
              </div>

              {showGuide.openai && (
                <ol className="list-decimal list-inside space-y-1 rounded bg-white border border-zinc-200 p-2 text-[11px] text-zinc-600">
                  <li>Create a secret key at platform.openai.com/api-keys (starts with sk-...).</li>
                  <li>
                    Or change the Base URL to use compatible providers (OpenRouter, Groq, or local
                    OpenAI servers).
                  </li>
                  <li>Click Test OpenAI to verify your model responds cleanly.</li>
                </ol>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                <input
                  type="password"
                  autoComplete="off"
                  placeholder={
                    status?.openai.configured
                      ? `Saved (${status.openai.masked_hint}) — replace`
                      : "sk-... (OpenAI API key)"
                  }
                  value={openaiInput}
                  onChange={(e) => setOpenaiInput(e.target.value)}
                  className="sm:col-span-2 rounded-md border border-zinc-300 bg-white px-2.5 py-1.5 font-mono text-xs text-zinc-900 focus:border-zinc-900 focus:outline-none"
                />
                <input
                  type="text"
                  placeholder="gpt-4o-mini"
                  value={openaiModel}
                  onChange={(e) => setOpenaiModel(e.target.value)}
                  className="rounded-md border border-zinc-300 bg-white px-2.5 py-1.5 font-mono text-xs text-zinc-900 focus:border-zinc-900 focus:outline-none"
                />
              </div>

              <input
                type="url"
                placeholder="https://api.openai.com/v1"
                value={openaiBaseUrl}
                onChange={(e) => setOpenaiBaseUrl(e.target.value)}
                className="w-full rounded-md border border-zinc-300 bg-white px-2.5 py-1.5 font-mono text-[11px] text-zinc-700 focus:border-zinc-900 focus:outline-none"
              />

              <div className="flex items-center space-x-2 pt-0.5">
                <button
                  type="button"
                  disabled={testingProvider === "openai"}
                  onClick={() => handleTest("openai")}
                  className="rounded border border-zinc-200 bg-white px-2 py-1 text-[11px] font-medium text-zinc-700 hover:bg-zinc-100 disabled:opacity-50"
                >
                  {testingProvider === "openai" ? "Testing..." : "Test OpenAI"}
                </button>
                {status?.openai.source === "vault" && (
                  <button
                    type="button"
                    onClick={() => handleClearSlot("openai")}
                    className="inline-flex items-center space-x-1 text-[11px] text-zinc-500 hover:text-zinc-900"
                  >
                    <Trash2 className="h-3 w-3" />
                    <span>Remove</span>
                  </button>
                )}
              </div>

              {verifyResults.openai && (
                <div
                  className={`flex items-start space-x-1.5 text-[11px] ${
                    verifyResults.openai.ok ? "text-emerald-700" : "text-amber-700"
                  }`}
                >
                  {verifyResults.openai.ok ? (
                    <CheckCircle2 className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                  ) : (
                    <AlertCircle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                  )}
                  <span>{verifyResults.openai.message}</span>
                </div>
              )}
            </div>
          </div>

          {/* Outbound Rate Limits, Pacing & Circuit Breakers */}
          <div className="rounded-md border border-zinc-200 p-3.5 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center space-x-1.5">
                <ShieldCheck className="h-3.5 w-3.5 text-zinc-700" />
                <span className="font-medium text-zinc-900">
                  Rate Limits, Pacing &amp; Anti-Block Safeguards
                </span>
              </div>
              <button
                type="button"
                disabled={resettingBreakers}
                onClick={async () => {
                  setResettingBreakers(true);
                  setErrorBanner(null);
                  try {
                    const updated = await resetOutboundCircuitBreakers();
                    setStatus(updated);
                  } catch (err) {
                    setErrorBanner(
                      err instanceof Error ? err.message : "Failed to reset host breakers."
                    );
                  } finally {
                    setResettingBreakers(false);
                  }
                }}
                className="rounded border border-zinc-200 bg-white px-2 py-0.5 text-[11px] font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-50"
              >
                {resettingBreakers ? "Resetting..." : "Reset host breakers"}
              </button>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-[11px]">
              <label className="space-y-1">
                <span className="text-zinc-500 block">API conc / host</span>
                <input
                  type="number"
                  min={1}
                  max={10}
                  value={apiConc}
                  onChange={(e) => setApiConc(Math.max(1, Math.min(10, Number(e.target.value) || 1)))}
                  className="w-full rounded border border-zinc-300 px-2 py-1 text-xs tabular-nums"
                />
              </label>
              <label className="space-y-1">
                <span className="text-zinc-500 block">Web conc / host</span>
                <input
                  type="number"
                  min={1}
                  max={6}
                  value={webConc}
                  onChange={(e) => setWebConc(Math.max(1, Math.min(6, Number(e.target.value) || 1)))}
                  className="w-full rounded border border-zinc-300 px-2 py-1 text-xs tabular-nums"
                />
              </label>
              <label className="space-y-1">
                <span className="text-zinc-500 block">Min delay (ms)</span>
                <input
                  type="number"
                  min={0}
                  max={10000}
                  value={minDelayMs}
                  onChange={(e) =>
                    setMinDelayMs(Math.max(0, Math.min(10000, Number(e.target.value) || 0)))
                  }
                  className="w-full rounded border border-zinc-300 px-2 py-1 text-xs tabular-nums"
                />
              </label>
              <label className="space-y-1">
                <span className="text-zinc-500 block">Jitter (ms)</span>
                <input
                  type="number"
                  min={0}
                  max={10000}
                  value={jitterMs}
                  onChange={(e) =>
                    setJitterMs(Math.max(0, Math.min(10000, Number(e.target.value) || 0)))
                  }
                  className="w-full rounded border border-zinc-300 px-2 py-1 text-xs tabular-nums"
                />
              </label>
              <label className="space-y-1">
                <span className="text-zinc-500 block">Max retries</span>
                <input
                  type="number"
                  min={0}
                  max={5}
                  value={maxRetries}
                  onChange={(e) =>
                    setMaxRetries(Math.max(0, Math.min(5, Number(e.target.value) || 0)))
                  }
                  className="w-full rounded border border-zinc-300 px-2 py-1 text-xs tabular-nums"
                />
              </label>
              <label className="space-y-1">
                <span className="text-zinc-500 block">Breaker errors</span>
                <input
                  type="number"
                  min={1}
                  max={20}
                  value={circuitFailures}
                  onChange={(e) =>
                    setCircuitFailures(Math.max(1, Math.min(20, Number(e.target.value) || 1)))
                  }
                  className="w-full rounded border border-zinc-300 px-2 py-1 text-xs tabular-nums"
                />
              </label>
              <label className="space-y-1">
                <span className="text-zinc-500 block">Cooldown window (sec)</span>
                <input
                  type="number"
                  min={10}
                  max={3600}
                  value={circuitCooldownSec}
                  onChange={(e) =>
                    setCircuitCooldownSec(
                      Math.max(10, Math.min(3600, Number(e.target.value) || 10))
                    )
                  }
                  className="w-full rounded border border-zinc-300 px-2 py-1 text-xs tabular-nums"
                />
              </label>
              <label className="space-y-1">
                <span className="text-zinc-500 block">
                  Places daily quota (today: {status?.outbound_safety?.places_requests_today ?? 0})
                </span>
                <input
                  type="number"
                  min={0}
                  max={100000}
                  value={placesDailyQuota}
                  onChange={(e) =>
                    setPlacesDailyQuota(
                      Math.max(0, Math.min(100000, Number(e.target.value) || 0))
                    )
                  }
                  className="w-full rounded border border-zinc-300 px-2 py-1 text-xs tabular-nums"
                />
              </label>
            </div>

            <label className="flex items-center space-x-2 text-[11px] text-zinc-700 cursor-pointer">
              <input
                type="checkbox"
                checked={rdapLookupEnabled}
                onChange={(e) => setRdapLookupEnabled(e.target.checked)}
                className="h-3.5 w-3.5 rounded border-zinc-300 text-zinc-900"
              />
              <span>Verify newly launched clinic domains via cached RDAP lookup</span>
            </label>

            {status?.outbound_safety && (
              <div className="text-[11px] text-zinc-500">
                Optional browser inspect:{" "}
                <strong className="text-zinc-800">
                  {status.outbound_safety.enable_browser_enrichment ||
                  status.outbound_safety.browser_ws_configured
                    ? "Enabled"
                    : "HTTP fallback only (set --profile browser + ENABLE_BROWSER_ENRICHMENT=true)"}
                </strong>
              </div>
            )}

            {status?.host_health && status.host_health.length > 0 && (
              <div className="rounded bg-zinc-50 border border-zinc-200 p-2 space-y-1 max-h-28 overflow-y-auto text-[11px]">
                {status.host_health.map((h) => (
                  <div key={h.host} className="flex items-center justify-between gap-2">
                    <span className="font-mono text-zinc-700 truncate">{h.host}</span>
                    <span
                      className={`shrink-0 font-medium ${
                        h.state === "open"
                          ? "text-rose-700"
                          : h.state === "degraded"
                            ? "text-amber-700"
                            : "text-emerald-700"
                      }`}
                    >
                      {h.state === "open"
                        ? `paused ${h.cooldown_remaining_sec}s`
                        : `${h.state} (${h.total_requests} req)`}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Vault Encryption & Key Backup/Recovery */}
          <div className="rounded-md border border-zinc-200 p-3.5 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center space-x-2">
                <Key className="h-3.5 w-3.5 text-zinc-500" />
                <span className="font-medium text-zinc-900">Vault Encryption &amp; Recovery</span>
                {status?.vault_encryption && (
                  <span className="rounded bg-emerald-50 border border-emerald-200 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700">
                    {status.vault_encryption.scheme} v{status.vault_encryption.version}
                    {status.vault_encryption.key_id ? ` · ${status.vault_encryption.key_id}` : ""}
                  </span>
                )}
              </div>
              <button
                type="button"
                onClick={() => setShowRecovery((v) => !v)}
                className="text-[11px] font-medium text-zinc-600 hover:text-zinc-900 underline decoration-zinc-300"
              >
                {showRecovery ? "Hide recovery" : "Key backup / restore"}
              </button>
            </div>

            {recoveryStatus && (
              <div className="rounded border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-[11px] text-emerald-800">
                {recoveryStatus}
              </div>
            )}

            {showRecovery && (
              <div className="space-y-2.5 pt-1 border-t border-zinc-100">
                <p className="text-[11px] text-zinc-500">
                  Back up or restore the Linux AES-256-GCM vault master key using a passphrase-protected PBKDF2 bundle.
                </p>
                <div className="flex items-center gap-2">
                  <input
                    type="password"
                    value={recoveryPassphrase}
                    onChange={(e) => setRecoveryPassphrase(e.target.value)}
                    placeholder="Recovery passphrase (min 12 chars)"
                    className="flex-1 rounded border border-zinc-300 px-2.5 py-1.5 text-xs text-zinc-900"
                  />
                  <button
                    type="button"
                    disabled={recoveryBusy}
                    onClick={handleExportRecovery}
                    className="rounded border border-zinc-300 bg-white px-2.5 py-1.5 text-[11px] font-medium text-zinc-800 hover:bg-zinc-50 disabled:opacity-50"
                  >
                    Export backup
                  </button>
                </div>

                {exportedBundle && (
                  <textarea
                    readOnly
                    rows={3}
                    value={exportedBundle}
                    className="w-full rounded border border-emerald-300 bg-emerald-50/40 p-2 font-mono text-[10px] text-zinc-800"
                  />
                )}

                <div className="flex items-start gap-2">
                  <textarea
                    rows={2}
                    value={recoveryBundleInput}
                    onChange={(e) => setRecoveryBundleInput(e.target.value)}
                    placeholder="Paste encrypted recovery bundle JSON to restore key..."
                    className="flex-1 rounded border border-zinc-300 p-2 font-mono text-[10px] text-zinc-900"
                  />
                  <button
                    type="button"
                    disabled={recoveryBusy}
                    onClick={handleRestoreRecovery}
                    className="rounded border border-zinc-300 bg-white px-2.5 py-1.5 text-[11px] font-medium text-zinc-800 hover:bg-zinc-50 disabled:opacity-50"
                  >
                    Restore key
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between border-t border-zinc-200 bg-zinc-50 px-5 py-3">
          <button
            type="button"
            disabled={loadingStatus}
            onClick={loadStatus}
            className="inline-flex items-center space-x-1 text-xs font-medium text-zinc-600 hover:text-zinc-900"
          >
            <RefreshCw className={`h-3 w-3 ${loadingStatus ? "animate-spin" : ""}`} />
            <span>Refresh status</span>
          </button>
          <div className="flex items-center space-x-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-md border border-zinc-200 bg-white px-3 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-100"
            >
              Close
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-md bg-zinc-900 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-zinc-800 disabled:opacity-50"
            >
              {saving ? "Saving..." : "Save privately"}
            </button>
          </div>
        </div>
      </form>
    </div>
  );
};
