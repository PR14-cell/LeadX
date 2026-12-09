"use client";

import React, { useState } from "react";
import { Search, ArrowRight, Download, RefreshCw } from "lucide-react";
import {
  Practice,
  RuntimeApiOverrides,
  DiscoveryProgressEvent,
  DiscoveryResult,
  discoverAllSourceLeadsStream,
  downloadExcelReport,
  exportToCsv,
} from "../lib/api";
import { COUNTRIES, getCountryMeta, getRegionsForCountry } from "../lib/regions";

interface ExtractorFormProps {
  onExtractionComplete: (result: DiscoveryResult) => void;
  onViewGrid: () => void;
  onSelectPractice: (practice: Practice) => void;
  apiOverrides: RuntimeApiOverrides;
  cmsNpiActive: boolean;
  onOpenConnections: () => void;
}

const SPECIALTY_PRESETS = [
  "Cardiology",
  "Primary Care",
  "Dental",
  "Dermatology",
  "Orthopedics",
  "Pediatrics",
  "Urgent Care",
  "MedSpa",
];

interface LiveCounters {
  stage: string;
  mapsFound: number;
  nppesFound: number;
  sitesChecked: number;
  sitesTotal: number;
  emailsFound: number;
  socialsFound: number;
  dupesRemoved: number;
}

export const ExtractorForm: React.FC<ExtractorFormProps> = ({
  onExtractionComplete,
  onViewGrid,
  onSelectPractice,
  apiOverrides,
  cmsNpiActive,
  onOpenConnections,
}) => {
  const [category, setCategory] = useState("Cardiology");
  const [customKeyword, setCustomKeyword] = useState("");
  const [country, setCountry] = useState("US");
  const [selectedState, setSelectedState] = useState("IL");
  const [city, setCity] = useState("");
  const [postalCode, setPostalCode] = useState("");
  const [officeSize, setOfficeSize] = useState<"any" | "solo" | "small" | "medium" | "enterprise">(
    "any"
  );
  const [priorityMode, setPriorityMode] = useState<"new_direct" | "balanced" | "enterprise">(
    "new_direct"
  );
  const [limit, setLimit] = useState(25);

  const [scrapeGoogleMaps, setScrapeGoogleMaps] = useState(true);
  const [scrapeNpi, setScrapeNpi] = useState(cmsNpiActive);
  const [scrapeOnsite, setScrapeOnsite] = useState(true);
  const [crossReferenceAi, setCrossReferenceAi] = useState(true);

  React.useEffect(() => {
    setScrapeNpi(cmsNpiActive);
  }, [cmsNpiActive]);

  const batchZipCount = postalCode
    .split(/[,;]+/)
    .map((s) => s.trim())
    .filter(Boolean).length;
  const batchCityCount = city
    .split(/[,;]+/)
    .map((s) => s.trim())
    .filter(Boolean).length;
  const batchTargetCount = Math.min(Math.max(batchZipCount, batchCityCount), 6);

  const [isExtracting, setIsExtracting] = useState(false);
  const [liveCounters, setLiveCounters] = useState<LiveCounters | null>(null);
  const [completedJob, setCompletedJob] = useState<{
    count: number;
    title: string;
    duration: string;
    fromCache: boolean;
    cachedAt?: string | null;
    duplicatesRemoved: number;
    emailsFound: number;
    aiModelUsed: string;
    leads: Practice[];
  } | null>(null);

  const countryMeta = getCountryMeta(country);
  const regionOptions = getRegionsForCountry(country);
  const activeSourcesCount = [
    scrapeGoogleMaps,
    scrapeNpi,
    scrapeOnsite,
    crossReferenceAi,
  ].filter(Boolean).length;

  const handleCountryChange = (nextCountry: string) => {
    setCountry(nextCountry);
    const meta = getCountryMeta(nextCountry);
    setSelectedState(meta.defaultRegion);
  };

  const runSearch = async (forceRefresh: boolean) => {
    if (activeSourcesCount === 0) return;

    const startedAt = performance.now();
    setIsExtracting(true);
    setLiveCounters({
      stage: forceRefresh ? "Revalidating sources..." : "Checking cache & sources...",
      mapsFound: 0,
      nppesFound: 0,
      sitesChecked: 0,
      sitesTotal: 0,
      emailsFound: 0,
      socialsFound: 0,
      dupesRemoved: 0,
    });

    const effectiveCategory = customKeyword.trim() || category;

    const handleProgress = (evt: DiscoveryProgressEvent) => {
      setLiveCounters((prev) => {
        const base = prev || {
          stage: "Running...",
          mapsFound: 0,
          nppesFound: 0,
          sitesChecked: 0,
          sitesTotal: 0,
          emailsFound: 0,
          socialsFound: 0,
          dupesRemoved: 0,
        };
        if (evt.stage === "cache_hit") {
          return {
            ...base,
            stage: "Loaded from cache",
            emailsFound: evt.emails_found ?? base.emailsFound,
            dupesRemoved: evt.duplicates_removed ?? base.dupesRemoved,
          };
        }
        if (evt.stage === "sources_fetched") {
          return {
            ...base,
            stage: "Pulling listings",
            mapsFound: evt.maps_found ?? 0,
            nppesFound: evt.nppes_found ?? 0,
          };
        }
        if (evt.stage === "onsite_progress") {
          return {
            ...base,
            stage: "Scraping websites & emails",
            sitesChecked: evt.sites_checked ?? 0,
            sitesTotal: evt.sites_total ?? 0,
            emailsFound: evt.emails_found ?? 0,
            socialsFound: evt.socials_found ?? 0,
          };
        }
        if (evt.stage === "dedupe") {
          return {
            ...base,
            stage: "Double-checking duplicates",
            dupesRemoved: evt.duplicates_removed ?? 0,
            emailsFound: evt.emails_found ?? base.emailsFound,
          };
        }
        if (evt.stage === "verify_progress") {
          return { ...base, stage: "Verifying matches" };
        }
        return base;
      });
    };

    try {
      const apiResponse = await discoverAllSourceLeadsStream(
        {
          category: effectiveCategory,
          country,
          state: selectedState,
          city: city.trim() || undefined,
          postal_code: postalCode.trim() || undefined,
          office_size: officeSize,
          priority_mode: priorityMode,
          limit,
          force_refresh: forceRefresh,
          sources: {
            npi: scrapeNpi,
            google_maps: scrapeGoogleMaps,
            websites: scrapeOnsite,
            search_engines: scrapeOnsite,
            social_media: scrapeOnsite,
            doximity: country === "US" || country === "ALL",
            ai_cross_reference: crossReferenceAi,
          },
          api_overrides: apiOverrides,
        },
        handleProgress
      );

      const elapsedSec = ((performance.now() - startedAt) / 1000).toFixed(1);
      onExtractionComplete(apiResponse);
      setCompletedJob({
        count: apiResponse.items.length,
        title: apiResponse.query_summary,
        duration: `${elapsedSec}s`,
        fromCache: apiResponse.from_cache,
        cachedAt: apiResponse.cached_at,
        duplicatesRemoved: apiResponse.duplicates_removed,
        emailsFound: apiResponse.emails_found,
        aiModelUsed: apiResponse.ai_model_used,
        leads: apiResponse.items,
      });
    } catch {
      alert("Search failed. Check that the backend server is running.");
    } finally {
      setIsExtracting(false);
    }
  };

  return (
    <div className="space-y-5 max-w-6xl">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-2">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-zinc-900">Search practices</h1>
          <p className="mt-1 text-[13px] text-zinc-500">
            Filter by country, state, specialty, ZIP/area code, and office size. Cached queries
            skip repeat scraping until you revalidate.
          </p>
        </div>

        <button
          type="button"
          onClick={onOpenConnections}
          className="text-xs font-medium text-zinc-600 hover:text-zinc-900 underline decoration-zinc-300 underline-offset-4 self-start sm:self-auto"
        >
          Configure Maps &amp; AI keys
        </button>
      </div>

      {/* Search Form */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          runSearch(false);
        }}
        className="rounded-lg border border-zinc-200 bg-white p-5 space-y-4"
      >
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-xs text-zinc-500 mr-1">Common:</span>
          {SPECIALTY_PRESETS.map((preset) => {
            const isSelected = category === preset && !customKeyword;
            return (
              <button
                key={preset}
                type="button"
                onClick={() => {
                  setCategory(preset);
                  setCustomKeyword("");
                }}
                className={`rounded-md px-2.5 py-1 text-xs font-medium transition-colors ${
                  isSelected
                    ? "bg-zinc-900 text-white"
                    : "bg-zinc-100 text-zinc-600 hover:bg-zinc-200/70 hover:text-zinc-900"
                }`}
              >
                {preset}
              </button>
            );
          })}
        </div>

        {/* Country -> State -> City -> ZIP -> Size -> Specialty */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-3">
          <div>
            <label className="block text-xs font-medium text-zinc-700 mb-1">Specialty</label>
            <div className="relative">
              <Search className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-zinc-400" />
              <input
                type="text"
                placeholder={category}
                value={customKeyword}
                onChange={(e) => setCustomKeyword(e.target.value)}
                className="w-full rounded-md border border-zinc-300 bg-white py-1.5 pl-8 pr-2.5 text-[13px] text-zinc-900 placeholder-zinc-400 focus:border-zinc-900 focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-zinc-700 mb-1">Country</label>
            <select
              value={country}
              onChange={(e) => handleCountryChange(e.target.value)}
              className="w-full rounded-md border border-zinc-300 bg-white py-1.5 px-2.5 text-[13px] text-zinc-900 focus:border-zinc-900 focus:outline-none"
            >
              {COUNTRIES.map((c) => (
                <option key={c.code} value={c.code}>
                  {c.name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-xs font-medium text-zinc-700 mb-1">
              {countryMeta.regionLabel}
            </label>
            <select
              value={selectedState}
              onChange={(e) => setSelectedState(e.target.value)}
              className="w-full rounded-md border border-zinc-300 bg-white py-1.5 px-2.5 text-[13px] text-zinc-900 focus:border-zinc-900 focus:outline-none"
            >
              {regionOptions.map((st) => (
                <option key={st.code} value={st.code}>
                  {st.name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-xs font-medium text-zinc-700 mb-1">City / cities</label>
            <input
              type="text"
              placeholder={country === "CA" ? "Toronto or Toronto, Ottawa" : "Chicago or Chicago, Evanston"}
              value={city}
              onChange={(e) => setCity(e.target.value)}
              className="w-full rounded-md border border-zinc-300 bg-white py-1.5 px-2.5 text-[13px] text-zinc-900 placeholder-zinc-400 focus:border-zinc-900 focus:outline-none"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-zinc-700 mb-1">
              ZIP / postal batch
            </label>
            <input
              type="text"
              placeholder={country === "US" ? "60611 or 60601, 60611" : "Postal or list"}
              maxLength={80}
              value={postalCode}
              onChange={(e) => setPostalCode(e.target.value)}
              className="w-full rounded-md border border-zinc-300 bg-white py-1.5 px-2.5 text-[13px] text-zinc-900 placeholder-zinc-400 focus:border-zinc-900 focus:outline-none"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-zinc-700 mb-1">Office size</label>
            <select
              value={officeSize}
              onChange={(e) => setOfficeSize(e.target.value as any)}
              className="w-full rounded-md border border-zinc-300 bg-white py-1.5 px-2 text-[13px] text-zinc-900 focus:border-zinc-900 focus:outline-none"
            >
              <option value="any">Any size</option>
              <option value="solo">Solo (1-2 users)</option>
              <option value="small">Small (2-5 users)</option>
              <option value="medium">Mid-size (6-15 users)</option>
              <option value="enterprise">Large (16+ users)</option>
            </select>
          </div>
        </div>

        {/* Footer Controls */}
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 pt-3 border-t border-zinc-100">
          <div className="flex flex-wrap items-center gap-4 text-xs text-zinc-700">
            <label className="inline-flex items-center space-x-1.5 cursor-pointer">
              <input
                type="checkbox"
                checked={scrapeGoogleMaps}
                onChange={(e) => setScrapeGoogleMaps(e.target.checked)}
                className="rounded border-zinc-300 text-zinc-900 focus:ring-zinc-900"
              />
              <span>Google Maps</span>
            </label>

            <label
              className={`inline-flex items-center space-x-1.5 ${
                (country !== "US" && country !== "ALL") || !cmsNpiActive
                  ? "opacity-60"
                  : "cursor-pointer"
              }`}
              title={
                !cmsNpiActive
                  ? "Set up CMS NPPES API in API Keys to enable US registry searches"
                  : country !== "US" && country !== "ALL"
                    ? "CMS NPPES covers US providers"
                    : ""
              }
            >
              <input
                type="checkbox"
                checked={scrapeNpi && (country === "US" || country === "ALL") && cmsNpiActive}
                disabled={(country !== "US" && country !== "ALL") || !cmsNpiActive}
                onChange={(e) => setScrapeNpi(e.target.checked)}
                className="rounded border-zinc-300 text-zinc-900 focus:ring-zinc-900"
              />
              <span>CMS NPPES (US)</span>
              {!cmsNpiActive && (country === "US" || country === "ALL") && (
                <button
                  type="button"
                  onClick={onOpenConnections}
                  className="text-[11px] text-zinc-600 hover:text-zinc-900 underline decoration-zinc-300"
                >
                  Setup
                </button>
              )}
            </label>

            <label className="inline-flex items-center space-x-1.5 cursor-pointer">
              <input
                type="checkbox"
                checked={scrapeOnsite}
                onChange={(e) => setScrapeOnsite(e.target.checked)}
                className="rounded border-zinc-300 text-zinc-900 focus:ring-zinc-900"
              />
              <span>Website, emails &amp; socials</span>
            </label>

            <label className="inline-flex items-center space-x-1.5 cursor-pointer">
              <input
                type="checkbox"
                checked={crossReferenceAi}
                onChange={(e) => setCrossReferenceAi(e.target.checked)}
                className="rounded border-zinc-300 text-zinc-900 focus:ring-zinc-900"
              />
              <span>Verify matches</span>
            </label>
          </div>

          <div className="flex items-center space-x-2">
            {batchTargetCount > 1 && (
              <span className="rounded bg-zinc-100 border border-zinc-200 px-2 py-1 text-[11px] font-medium text-zinc-700 tabular-nums">
                Batch: {batchTargetCount} targets
              </span>
            )}
            <select
              value={priorityMode}
              onChange={(e) => setPriorityMode(e.target.value as any)}
              aria-label="Lead priority"
              className="rounded-md border border-zinc-300 bg-white py-1.5 px-2.5 text-xs font-medium text-zinc-700"
            >
              <option value="new_direct">Priority: New &amp; direct line</option>
              <option value="balanced">Priority: Balanced</option>
              <option value="enterprise">Priority: Large groups</option>
            </select>

            <select
              value={limit}
              onChange={(e) => setLimit(Number(e.target.value))}
              aria-label="Result limit"
              className="rounded-md border border-zinc-300 bg-white py-1.5 px-2.5 text-xs font-medium text-zinc-700"
            >
              <option value={10}>10 rows</option>
              <option value={25}>25 rows</option>
              <option value={50}>50 rows</option>
            </select>

            <button
              type="submit"
              disabled={isExtracting || activeSourcesCount === 0}
              className="rounded-md bg-zinc-900 px-4 py-1.5 text-xs font-medium text-white hover:bg-zinc-800 disabled:opacity-50 transition-colors"
            >
              {isExtracting ? "Scraping..." : "Search"}
            </button>
          </div>
        </div>

        {/* Live Numbers Counter Strip while scraping */}
        {isExtracting && liveCounters && (
          <div className="rounded-md border border-zinc-200 bg-zinc-50 px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="font-medium text-zinc-800">{liveCounters.stage}</span>
            <div className="flex flex-wrap items-center gap-4 tabular-nums text-zinc-600">
              <span>
                Maps: <strong className="text-zinc-900">{liveCounters.mapsFound}</strong>
              </span>
              <span>
                NPPES: <strong className="text-zinc-900">{liveCounters.nppesFound}</strong>
              </span>
              <span>
                Sites:{" "}
                <strong className="text-zinc-900">
                  {liveCounters.sitesChecked}/{liveCounters.sitesTotal}
                </strong>
              </span>
              <span>
                Emails: <strong className="text-zinc-900">{liveCounters.emailsFound}</strong>
              </span>
              <span>
                Socials: <strong className="text-zinc-900">{liveCounters.socialsFound}</strong>
              </span>
              <span>
                Dupes removed: <strong className="text-zinc-900">{liveCounters.dupesRemoved}</strong>
              </span>
            </div>
          </div>
        )}
      </form>

      {/* Results Preview Table */}
      {completedJob && (
        <div className="rounded-lg border border-zinc-200 bg-white overflow-hidden">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-zinc-200 bg-zinc-50 px-4 py-2.5">
            <div className="flex flex-wrap items-center gap-2 text-xs text-zinc-700">
              <span className="font-semibold text-zinc-900">{completedJob.count} results</span>
              <span>for {completedJob.title}</span>
              <span className="text-zinc-400 tabular-nums">
                &middot; {completedJob.emailsFound} emails &middot; {completedJob.duplicatesRemoved}{" "}
                dupes removed &middot; {completedJob.duration}
              </span>
              {completedJob.fromCache && (
                <span className="rounded bg-emerald-50 border border-emerald-200 px-1.5 py-0.5 text-[11px] font-medium text-emerald-700">
                  Cached
                </span>
              )}
            </div>

            <div className="flex items-center space-x-2">
              <button
                onClick={() => runSearch(true)}
                disabled={isExtracting}
                title="Skip cache and scrape fresh data"
                className="inline-flex items-center space-x-1 rounded-md border border-zinc-200 bg-white px-2.5 py-1 text-xs font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-50"
              >
                <RefreshCw className={`h-3 w-3 ${isExtracting ? "animate-spin" : ""}`} />
                <span>Revalidate</span>
              </button>
              <button
                onClick={() => exportToCsv(completedJob.leads)}
                className="inline-flex items-center space-x-1 rounded-md border border-zinc-200 bg-white px-2.5 py-1 text-xs font-medium text-zinc-700 hover:bg-zinc-50"
              >
                <Download className="h-3 w-3" />
                <span>CSV</span>
              </button>
              <button
                onClick={() => downloadExcelReport(completedJob.leads)}
                className="inline-flex items-center space-x-1 rounded-md border border-zinc-200 bg-white px-2.5 py-1 text-xs font-medium text-zinc-700 hover:bg-zinc-50"
              >
                <Download className="h-3 w-3" />
                <span>Excel</span>
              </button>
              <button
                onClick={onViewGrid}
                className="inline-flex items-center space-x-1 rounded-md bg-zinc-900 px-2.5 py-1 text-xs font-medium text-white hover:bg-zinc-800"
              >
                <span>View all</span>
                <ArrowRight className="h-3 w-3" />
              </button>
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-zinc-200 text-left text-xs">
              <thead className="bg-zinc-50/50 text-[11px] font-medium uppercase tracking-wider text-zinc-500">
                <tr>
                  <th className="px-4 py-2.5">Facility</th>
                  <th className="px-4 py-2.5">Provider</th>
                  <th className="px-4 py-2.5">Phone &amp; Email</th>
                  <th className="px-4 py-2.5">Address</th>
                  <th className="px-4 py-2.5">Users</th>
                  <th className="px-4 py-2.5">Rating</th>
                  <th className="px-4 py-2.5">Score</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-100">
                {completedJob.leads.slice(0, 12).map((lead) => (
                  <tr
                    key={lead.id}
                    onClick={() => onSelectPractice(lead)}
                    className="cursor-pointer hover:bg-zinc-50 transition-colors"
                  >
                    <td className="px-4 py-2.5 font-medium text-zinc-900">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span>{lead.facility_name || lead.name}</span>
                        {lead.is_newly_opened && (
                          <span className="rounded bg-emerald-50 border border-emerald-200 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700">
                            New
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-4 py-2.5 text-zinc-600">{lead.provider_name || "—"}</td>
                    <td className="px-4 py-2.5 text-zinc-700">
                      <div className="flex items-center space-x-1.5 tabular-nums whitespace-nowrap">
                        <span>{lead.primary_phone || "—"}</span>
                        {lead.phone_type === "direct_local" && (
                          <span
                            title={lead.phone_type_note || "Direct local line"}
                            className="rounded bg-emerald-50 px-1 text-[9px] font-medium text-emerald-700"
                          >
                            Direct
                          </span>
                        )}
                        {(lead.phone_type === "toll_free" || lead.phone_type === "likely_ivr") && (
                          <span
                            title={lead.phone_type_note || "Likely IVR / Toll-free"}
                            className="rounded bg-amber-50 px-1 text-[9px] font-medium text-amber-700"
                          >
                            IVR
                          </span>
                        )}
                      </div>
                      {lead.primary_email && (
                        <div className="text-[11px] text-zinc-500 flex items-center space-x-1">
                          <span>{lead.primary_email}</span>
                          {lead.email_mx_valid === true && (
                            <span
                              title="Verified MX record"
                              className="rounded bg-emerald-50 px-1 text-[9px] font-medium text-emerald-700"
                            >
                              MX
                            </span>
                          )}
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-2.5 text-zinc-600">
                      {lead.address || `${lead.city}, ${lead.state}`}
                    </td>
                    <td className="px-4 py-2.5 text-zinc-700 tabular-nums">
                      {lead.users_count ?? lead.provider_count ?? 1}
                    </td>
                    <td className="px-4 py-2.5 text-zinc-700 tabular-nums whitespace-nowrap">
                      {lead.google_rating
                        ? `${lead.google_rating} (${lead.google_reviews_count || 0})`
                        : "—"}
                    </td>
                    <td className="px-4 py-2.5 text-zinc-900 font-medium tabular-nums">
                      {Math.round(lead.lead_score ?? 80)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
