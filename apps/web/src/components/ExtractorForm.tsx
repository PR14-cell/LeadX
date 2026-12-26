"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  Search,
  ArrowRight,
  Download,
  RefreshCw,
  Square,
  Pause,
  Play,
  X,
  ChevronDown,
  Check,
  ShieldBan,
} from "lucide-react";
import {
  BackgroundDiscoveryRun,
  Practice,
  RuntimeApiOverrides,
  DiscoveryProgressEvent,
  DiscoveryResult,
  controlDiscoveryRun,
  discoverAllSourceLeadsStream,
  downloadExcelReport,
  exportToCsv,
  fetchBackgroundDiscoveryRun,
  fetchDiscoveryRuns,
  launchBackgroundDiscoveryRun,
  loadHistoryRun,
  mapPartialLeadPreview,
  streamBackgroundDiscoveryRun,
} from "../lib/api";
import { COUNTRIES, getCountryMeta, getRegionsForCountry } from "../lib/regions";
import { getPhoneBadgeMeta, formatOwnershipLabel } from "../lib/leadBadges";

interface ExtractorFormProps {
  onExtractionComplete: (result: DiscoveryResult) => void;
  onViewGrid: () => void;
  onSelectPractice: (practice: Practice) => void;
  apiOverrides: RuntimeApiOverrides;
  cmsNpiActive: boolean;
  googleMapsActive?: boolean;
  onOpenConnections: () => void;
  isAuthenticated?: boolean;
}

const CATEGORY_CATALOG = [
  "Cardiology",
  "Primary Care",
  "Dental",
  "Dermatology",
  "Orthopedics",
  "Pediatrics",
  "Urgent Care",
  "MedSpa",
  "Family Medicine",
  "Internal Medicine",
  "Ophthalmology",
  "OB/GYN",
  "Physical Therapy",
  "Chiropractic",
  "Psychiatry",
  "Podiatry",
  "ENT",
  "Sports Medicine",
  "Pain Management",
  "Endocrinology",
];

const CATEGORY_GROUPS: { name: string; items: string[] }[] = [
  {
    name: "New Direct-Pay Clinics",
    items: ["MedSpa", "Dermatology", "Cardiology"],
  },
  {
    name: "Independent Outpatient & Primary",
    items: ["Primary Care", "Family Medicine", "Dental", "Physical Therapy"],
  },
  {
    name: "Walk-In & Specialty Clinics",
    items: ["Urgent Care", "Pediatrics", "Podiatry", "Chiropractic"],
  },
];

const QUICK_TRY_SPECIALTIES = [
  "Cardiology",
  "Primary Care",
  "Dental",
  "Dermatology",
  "Urgent Care",
  "MedSpa",
];

const DEFAULT_EXCLUDED_BRANDS_TEXT =
  "Concentra, GoHealth, CityMD, FastMed, AFC, Advocate, OSF, Aspen Dental, MinuteClinic";
const ACTIVE_BG_RUN_STORAGE_KEY = "leadx_active_background_run_id";

function getStoredBgRunId(): string | null {
  if (typeof window === "undefined") return null;
  try {
    return window.localStorage.getItem(ACTIVE_BG_RUN_STORAGE_KEY);
  } catch {
    return null;
  }
}

function setStoredBgRunId(runId: string | null): void {
  if (typeof window === "undefined") return;
  try {
    if (runId) {
      window.localStorage.setItem(ACTIVE_BG_RUN_STORAGE_KEY, runId);
    } else {
      window.localStorage.removeItem(ACTIVE_BG_RUN_STORAGE_KEY);
    }
  } catch {
    // Ignore storage unavailability
  }
}

function mapRunToCounters(run: BackgroundDiscoveryRun): LiveCounters {
  const c = run.cursor_state || {};
  const rawStage = String(c.stage || run.status || "running");
  const rawPhase = String((c as Record<string, unknown>).phase || "");
  let stageLabel = "Running background sweep...";
  if (run.status === "queued" || rawStage === "queued") {
    stageLabel = "Queued background job...";
  } else if (run.status === "paused") {
    stageLabel = "Paused on server (resumable)";
  } else if (rawStage === "cache_hit") {
    stageLabel = "Loaded from cache";
  } else if (rawStage === "sources_fetched") {
    stageLabel = "Pulling listings in background";
  } else if (rawStage === "onsite_progress") {
    if (rawPhase === "search_websites") {
      stageLabel = "Finding missing websites in background";
    } else if (rawPhase === "directories") {
      stageLabel = "Checking directories & socials in background";
    } else if (rawPhase === "discovered_sites") {
      stageLabel = "Scraping discovered websites in background";
    } else {
      stageLabel = "Scraping websites & emails in background";
    }
  } else if (rawStage === "dedupe") {
    stageLabel = "Double-checking duplicates";
  } else if (rawStage === "verify_progress") {
    stageLabel = "Verifying matches in background";
  } else if (rawStage === "finalizing") {
    stageLabel = "Finalizing results...";
  } else if (run.status === "succeeded" || rawStage === "completed") {
    stageLabel = "Completed";
  }
  return {
    stage: stageLabel,
    mapsFound: Number(c.maps_found ?? 0),
    nppesFound: Number(c.nppes_found ?? 0),
    sitesChecked: Number(c.sites_checked ?? 0),
    sitesTotal: Number(c.sites_total ?? 0),
    sitesFailed: Number(c.sites_failed ?? 0),
    emailsFound: Number(c.emails_found ?? run.result_summary?.emails_found ?? 0),
    socialsFound: Number(c.socials_found ?? 0),
    dupesRemoved: Number(c.duplicates_removed ?? run.duplicates_removed ?? 0),
    progressPct:
      run.status === "succeeded"
        ? 100
        : rawStage === "finalizing"
          ? 92
          : rawStage === "dedupe"
            ? 84
            : rawStage === "verify_progress"
              ? 78
              : rawStage === "onsite_progress"
                ? 25 +
                  Math.round(
                    (Number(c.sites_checked ?? 0) / Math.max(1, Number(c.sites_total ?? 1))) * 48
                  )
                : rawStage === "sources_fetched"
                  ? 22
                  : 8,
  };
}

interface LiveCounters {
  stage: string;
  mapsFound: number;
  nppesFound: number;
  sitesChecked: number;
  sitesTotal: number;
  sitesFailed: number;
  emailsFound: number;
  socialsFound: number;
  dupesRemoved: number;
  progressPct: number;
}

export const ExtractorForm: React.FC<ExtractorFormProps> = ({
  onExtractionComplete,
  onViewGrid,
  onSelectPractice,
  apiOverrides,
  cmsNpiActive,
  googleMapsActive = false,
  onOpenConnections,
  isAuthenticated = true,
}) => {
  // Multi-category & custom keyword
  const [selectedCategories, setSelectedCategories] = useState<string[]>(["Cardiology"]);
  const [categorySearch, setCategorySearch] = useState("");
  const [customKeywordInput, setCustomKeywordInput] = useState("");
  const [isCategoryMenuOpen, setIsCategoryMenuOpen] = useState(false);
  const [categoryTab, setCategoryTab] = useState<"categories" | "groups">("categories");

  // Multi-location (country + multi-state checkboxes + city/zip)
  const [country, setCountry] = useState("US");
  const [selectedStates, setSelectedStates] = useState<string[]>(["ALL"]);
  const [stateSearch, setStateSearch] = useState("");
  const [isLocationMenuOpen, setIsLocationMenuOpen] = useState(false);
  const [city, setCity] = useState("");
  const [postalCode, setPostalCode] = useState("");
  const [officeSize, setOfficeSize] = useState<"any" | "solo" | "small" | "medium" | "enterprise">(
    "any"
  );

  // Results limit & All Available toggle
  const [limitInput, setLimitInput] = useState("25");
  const [allAvailable, setAllAvailable] = useState(false);

  // Priority, new-clinic & corporate chain filters
  const [priorityMode, setPriorityMode] = useState<"new_direct" | "balanced" | "enterprise">(
    "new_direct"
  );
  const [lineFilter, setLineFilter] = useState<
    "any" | "verified_direct" | "likely_direct" | "direct_local" | "new_small_direct"
  >("any");
  const [maxReviewsOption, setMaxReviewsOption] = useState<string>("any");
  const [excludeChains, setExcludeChains] = useState(true);
  const [customExcludedBrands, setCustomExcludedBrands] = useState(DEFAULT_EXCLUDED_BRANDS_TEXT);
  const [showBrandEditor, setShowBrandEditor] = useState(false);
  const [dedupeSharedDirectors, setDedupeSharedDirectors] = useState(false);

  const mapsKeyAvailable = Boolean(googleMapsActive || apiOverrides.google_maps_api_key?.trim());

  // Sources
  const [scrapeGoogleMaps, setScrapeGoogleMaps] = useState(mapsKeyAvailable);
  const [scrapeNpi, setScrapeNpi] = useState(cmsNpiActive);
  const [scrapeOnsite, setScrapeOnsite] = useState(true);
  const [crossReferenceAi, setCrossReferenceAi] = useState(true);

  useEffect(() => {
    setScrapeNpi(cmsNpiActive);
  }, [cmsNpiActive]);

  useEffect(() => {
    setScrapeGoogleMaps(mapsKeyAvailable);
  }, [mapsKeyAvailable]);

  const categoryBoxRef = useRef<HTMLDivElement | null>(null);
  const locationBoxRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const onDocMouseDown = (evt: MouseEvent) => {
      if (categoryBoxRef.current && !categoryBoxRef.current.contains(evt.target as Node)) {
        setIsCategoryMenuOpen(false);
      }
      if (locationBoxRef.current && !locationBoxRef.current.contains(evt.target as Node)) {
        setIsLocationMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocMouseDown);
    return () => document.removeEventListener("mousedown", onDocMouseDown);
  }, []);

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
  const [backgroundMode, setBackgroundMode] = useState(true);
  const [elapsedSec, setElapsedSec] = useState(0);
  const extractStartedRef = useRef<number | null>(null);
  const partialLeadsRef = useRef<Practice[]>([]);
  const [activeBgRun, setActiveBgRun] = useState<BackgroundDiscoveryRun | null>(null);
  const [bgControlBusy, setBgControlBusy] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [liveCounters, setLiveCounters] = useState<LiveCounters | null>(null);
  const [stopSummary, setStopSummary] = useState<{
    stage: string;
    mapsFound: number;
    nppesFound: number;
    sitesChecked: number;
    sitesTotal: number;
    sitesFailed: number;
    partialCount: number;
  } | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const stoppedByUserRef = useRef(false);
  const onExtractionCompleteRef = useRef(onExtractionComplete);
  onExtractionCompleteRef.current = onExtractionComplete;

  useEffect(() => {
    if (!isExtracting) {
      extractStartedRef.current = null;
      return;
    }
    if (extractStartedRef.current === null) {
      extractStartedRef.current = Date.now();
    }
    const timer = setInterval(() => {
      if (extractStartedRef.current !== null) {
        setElapsedSec((Date.now() - extractStartedRef.current) / 1000);
      }
    }, 500);
    return () => clearInterval(timer);
  }, [isExtracting]);

  const [completedJob, setCompletedJob] = useState<{
    count: number;
    title: string;
    duration: string;
    fromCache: boolean;
    cachedAt?: string | null;
    duplicatesRemoved: number;
    emailsFound: number;
    aiModelUsed: string;
    warnings: string[];
    leads: Practice[];
  } | null>(null);

  const finalizeCompletedBgRun = async (finalRun: BackgroundDiscoveryRun) => {
    const historyId =
      finalRun.result_summary?.history_id || finalRun.cursor_state?.history_id || null;
    if (historyId) {
      const apiResponse = await loadHistoryRun(historyId);
      const durationSec =
        typeof finalRun.duration_ms === "number" && finalRun.duration_ms > 0
          ? (finalRun.duration_ms / 1000).toFixed(1)
          : "—";
      onExtractionCompleteRef.current(apiResponse);
      setCompletedJob({
        count: apiResponse.items.length,
        title: apiResponse.query_summary,
        duration: `${durationSec}s`,
        fromCache: apiResponse.from_cache,
        cachedAt: apiResponse.cached_at,
        duplicatesRemoved: apiResponse.duplicates_removed,
        emailsFound: apiResponse.emails_found,
        aiModelUsed: apiResponse.ai_model_used,
        warnings: finalRun.result_summary?.warnings || apiResponse.warnings || [],
        leads: apiResponse.items,
      });
    }
    setStoredBgRunId(null);
    setActiveBgRun(null);
  };

  const attachToBackgroundRun = async (
    runId: string,
    initialRun?: BackgroundDiscoveryRun
  ): Promise<void> => {
    abortControllerRef.current?.abort();
    const controller = new AbortController();
    abortControllerRef.current = controller;
    stoppedByUserRef.current = false;

    setStoredBgRunId(runId);
    setStopSummary(null);
    setSearchError(null);
    if (initialRun) {
      setActiveBgRun(initialRun);
      setLiveCounters(mapRunToCounters(initialRun));
    }

    if (initialRun && initialRun.status === "paused") {
      setIsExtracting(false);
      abortControllerRef.current = null;
      return;
    }

    setIsExtracting(true);
    try {
      const finalRun = await streamBackgroundDiscoveryRun(
        runId,
        (updated) => {
          if (controller.signal.aborted) return;
          const cursorPartials = (updated.cursor_state as Record<string, unknown> | null)
            ?.partial_leads;
          if (Array.isArray(cursorPartials) && cursorPartials.length > 0) {
            partialLeadsRef.current = cursorPartials.map(mapPartialLeadPreview);
          }
          setActiveBgRun(updated);
          setLiveCounters(mapRunToCounters(updated));
        },
        { signal: controller.signal }
      );
      if (controller.signal.aborted) return;

      if (finalRun.status === "succeeded") {
        await finalizeCompletedBgRun(finalRun);
      } else if (finalRun.status === "paused") {
        setActiveBgRun(finalRun);
        setLiveCounters(mapRunToCounters(finalRun));
      } else if (finalRun.status === "cancelled") {
        const snap = mapRunToCounters(finalRun);
        setStoredBgRunId(null);
        setActiveBgRun(null);
        setStopSummary({
          stage: "Cancelled background job",
          mapsFound: snap.mapsFound,
          nppesFound: snap.nppesFound,
          sitesChecked: snap.sitesChecked,
          sitesTotal: snap.sitesTotal,
          sitesFailed: snap.sitesFailed,
          partialCount: partialLeadsRef.current.length,
        });
      } else {
        setStoredBgRunId(null);
        setActiveBgRun(null);
        setSearchError(finalRun.error_message || "Background search failed on server.");
      }
    } catch (err) {
      if (controller.signal.aborted || (err instanceof DOMException && err.name === "AbortError")) {
        return;
      }
      setSearchError(
        err instanceof Error && err.message.trim()
          ? err.message
          : "Lost connection while tracking background run. Check Intelligence or reload."
      );
    } finally {
      if (abortControllerRef.current === controller) {
        abortControllerRef.current = null;
        setIsExtracting(false);
      }
    }
  };

  useEffect(() => {
    if (!isAuthenticated) {
      return () => {
        abortControllerRef.current?.abort();
      };
    }
    let active = true;
    const reconnectIfNeeded = async () => {
      const storedId = getStoredBgRunId();
      try {
        if (storedId) {
          const run = await fetchBackgroundDiscoveryRun(storedId).catch(() => null);
          if (!active) return;
          if (run) {
            if (run.status === "queued" || run.status === "running" || run.status === "paused") {
              setBackgroundMode(true);
              await attachToBackgroundRun(run.id, run);
              return;
            }
            if (run.status === "succeeded") {
              await finalizeCompletedBgRun(run);
              return;
            }
            setStoredBgRunId(null);
          } else {
            setStoredBgRunId(null);
          }
        }
        const recentRuns = await fetchDiscoveryRuns().catch(() => []);
        if (!active || abortControllerRef.current) return;
        const activeOnServer = recentRuns.find(
          (r) => r.status === "running" || r.status === "queued"
        );
        if (activeOnServer && !abortControllerRef.current) {
          setBackgroundMode(true);
          await attachToBackgroundRun(activeOnServer.id, activeOnServer);
        }
      } catch {
        // Ignore transient reconnect error on initial mount
      }
    };
    reconnectIfNeeded();
    return () => {
      active = false;
      abortControllerRef.current?.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isAuthenticated]);

  const countryMeta = getCountryMeta(country);
  const allRegionOptions = getRegionsForCountry(country);
  const selectableRegions = allRegionOptions.filter((r) => r.code !== "ALL");
  const isAllStatesSelected =
    selectedStates.includes("ALL") ||
    (selectableRegions.length > 0 && selectedStates.length >= selectableRegions.length);
  const regionPlural =
    country === "IN" ? "states & UTs" : `${countryMeta.regionLabel.toLowerCase()}s`;

  const activeSourcesCount = [
    scrapeGoogleMaps,
    scrapeNpi,
    scrapeOnsite,
    crossReferenceAi,
  ].filter(Boolean).length;

  const resolveEffectiveLimit = (): number => {
    if (allAvailable) return 500;
    const parsed = Number.parseInt(limitInput, 10);
    if (Number.isNaN(parsed)) return 25;
    return Math.min(500, Math.max(1, parsed));
  };

  const handleCountryChange = (nextCountry: string) => {
    setCountry(nextCountry);
    setSelectedStates(["ALL"]);
    setStateSearch("");
  };

  const toggleCategory = (cat: string) => {
    setSelectedCategories((prev) => {
      if (prev.includes(cat)) {
        const next = prev.filter((c) => c !== cat);
        return next.length > 0 ? next : [cat];
      }
      return [...prev, cat];
    });
  };

  const addCustomCategory = () => {
    const clean = customKeywordInput.trim();
    if (!clean) return;
    setSelectedCategories((prev) => (prev.includes(clean) ? prev : [...prev, clean]));
    setCustomKeywordInput("");
  };

  const toggleStateCode = (code: string) => {
    setSelectedStates((prev) => {
      const cleaned = prev.filter((s) => s !== "ALL");
      if (cleaned.includes(code)) {
        const next = cleaned.filter((s) => s !== code);
        return next;
      }
      return [...cleaned, code];
    });
  };

  const handleSelectAllStates = () => {
    if (isAllStatesSelected) {
      setSelectedStates([]);
    } else {
      setSelectedStates(["ALL"]);
    }
  };

  const formatStatesButtonLabel = () => {
    if (country === "ALL") return "All countries";
    if (isAllStatesSelected) {
      return `All ${country} ${regionPlural} (${selectableRegions.length || 1})`;
    }
    if (selectedStates.length === 0) {
      return `All ${country} ${regionPlural}`;
    }
    if (selectedStates.length <= 2) {
      return selectedStates
        .map((c) => allRegionOptions.find((r) => r.code === c)?.name || c)
        .join(", ");
    }
    return `${selectedStates.slice(0, 2).join(", ")} +${selectedStates.length - 2} more`;
  };

  const handleBackgroundControl = async (action: "pause" | "cancel" | "resume") => {
    if (!activeBgRun) return;
    setBgControlBusy(true);
    setSearchError(null);
    try {
      if (action === "cancel" || action === "pause") {
        abortControllerRef.current?.abort();
        abortControllerRef.current = null;
        setIsExtracting(false);
      }
      const updated = await controlDiscoveryRun(activeBgRun.id, action);
      if (action === "resume") {
        await attachToBackgroundRun(updated.id, updated);
      } else if (action === "pause") {
        setStoredBgRunId(updated.id);
        setActiveBgRun(updated);
        setLiveCounters(mapRunToCounters(updated));
      } else {
        setStoredBgRunId(null);
        const snap = mapRunToCounters(updated);
        setActiveBgRun(null);
        setStopSummary({
          stage: "Cancelled background job",
          mapsFound: snap.mapsFound,
          nppesFound: snap.nppesFound,
          sitesChecked: snap.sitesChecked,
          sitesTotal: snap.sitesTotal,
          sitesFailed: snap.sitesFailed,
          partialCount: partialLeadsRef.current.length,
        });
      }
    } catch (err) {
      // Refresh authoritative server status so pause/cancel conflicts never strand UI
      const fresh = await fetchBackgroundDiscoveryRun(activeBgRun.id).catch(() => null);
      if (fresh) {
        if (fresh.status === "succeeded") {
          await finalizeCompletedBgRun(fresh).catch(() => {});
        } else {
          setActiveBgRun(fresh);
          setLiveCounters(mapRunToCounters(fresh));
        }
      }
      setSearchError(
        err instanceof Error && err.message.trim()
          ? err.message
          : `Could not ${action} background job.`
      );
    } finally {
      setBgControlBusy(false);
    }
  };

  const handleStopSearch = () => {
    const partials = partialLeadsRef.current;
    if (partials.length > 0) {
      setCompletedJob({
        count: partials.length,
        title: "Partial results (stopped early)",
        duration: `${elapsedSec.toFixed(1)}s`,
        fromCache: false,
        duplicatesRemoved: liveCounters?.dupesRemoved ?? 0,
        emailsFound: partials.filter((l) => Boolean(l.primary_email)).length,
        aiModelUsed: "Partial",
        warnings: [
          "Search stopped before all enrichments finished — showing leads already gathered.",
        ],
        leads: partials,
      });
    }
    if (activeBgRun) {
      void handleBackgroundControl("cancel");
      return;
    }
    stoppedByUserRef.current = true;
    abortControllerRef.current?.abort();
    abortControllerRef.current = null;
    setIsExtracting(false);
    setStopSummary(
      liveCounters
        ? {
            stage: liveCounters.stage,
            mapsFound: liveCounters.mapsFound,
            nppesFound: liveCounters.nppesFound,
            sitesChecked: liveCounters.sitesChecked,
            sitesTotal: liveCounters.sitesTotal,
            sitesFailed: liveCounters.sitesFailed,
            partialCount: partials.length,
          }
        : {
            stage: "Cancelled by user",
            mapsFound: 0,
            nppesFound: 0,
            sitesChecked: 0,
            sitesTotal: 0,
            sitesFailed: 0,
            partialCount: partials.length,
          }
    );
  };

  const runSearch = async (forceRefresh: boolean) => {
    if (activeSourcesCount === 0) return;

    const effectiveLimit = resolveEffectiveLimit();
    if (!allAvailable) {
      setLimitInput(String(effectiveLimit));
    }

    const categoriesPayload =
      selectedCategories.length > 0 ? selectedCategories : ["Cardiology"];
    const statesPayload =
      isAllStatesSelected || selectedStates.length === 0 ? ["ALL"] : selectedStates;
    const maxReviewsNum = maxReviewsOption === "any" ? null : Number(maxReviewsOption);
    const parsedExcludedBrands = customExcludedBrands
      .split(/[,;]+/)
      .map((b) => b.trim())
      .filter(Boolean);

    const requestPayload = {
      category: categoriesPayload[0],
      categories: categoriesPayload,
      country,
      state: statesPayload[0],
      states: statesPayload,
      city: city.trim() || undefined,
      postal_code: postalCode.trim() || undefined,
      office_size: officeSize,
      priority_mode: priorityMode,
      limit: effectiveLimit,
      all_available: allAvailable,
      max_reviews: maxReviewsNum,
      line_filter: lineFilter,
      exclude_chains: excludeChains,
      excluded_brands: excludeChains ? parsedExcludedBrands : [],
      dedupe_shared_directors: dedupeSharedDirectors,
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
    };

    setStopSummary(null);
    setSearchError(null);
    setIsCategoryMenuOpen(false);
    setIsLocationMenuOpen(false);
    partialLeadsRef.current = [];
    setElapsedSec(0);
    extractStartedRef.current = Date.now();

    if (backgroundMode) {
      stoppedByUserRef.current = false;
      setLiveCounters({
        stage: "Queueing background sweep...",
        mapsFound: 0,
        nppesFound: 0,
        sitesChecked: 0,
        sitesTotal: 0,
        sitesFailed: 0,
        emailsFound: 0,
        socialsFound: 0,
        dupesRemoved: 0,
        progressPct: 6,
      });
      setIsExtracting(true);
      try {
        const createdRun = await launchBackgroundDiscoveryRun(requestPayload);
        if (stoppedByUserRef.current) {
          await controlDiscoveryRun(createdRun.id, "cancel").catch(() => {});
          setIsExtracting(false);
          return;
        }
        await attachToBackgroundRun(createdRun.id, createdRun);
      } catch (err) {
        setIsExtracting(false);
        const msg =
          err instanceof Error && err.message.trim()
            ? err.message
            : "Failed to queue background search.";
        setSearchError(msg);
      }
      return;
    }

    abortControllerRef.current?.abort();
    const controller = new AbortController();
    abortControllerRef.current = controller;
    stoppedByUserRef.current = false;

    const startedAt = performance.now();
    setActiveBgRun(null);
    setStoredBgRunId(null);
    setIsExtracting(true);
    setLiveCounters({
      stage: forceRefresh ? "Revalidating sources..." : "Checking cache & sources...",
      mapsFound: 0,
      nppesFound: 0,
      sitesChecked: 0,
      sitesTotal: 0,
      sitesFailed: 0,
      emailsFound: 0,
      socialsFound: 0,
      dupesRemoved: 0,
      progressPct: 8,
    });

    const handleProgress = (evt: DiscoveryProgressEvent) => {
      if (controller.signal.aborted) return;
      if (Array.isArray(evt.partial_leads) && evt.partial_leads.length > 0) {
        partialLeadsRef.current = evt.partial_leads.map(mapPartialLeadPreview);
      }
      setLiveCounters((prev) => {
        const base = prev || {
          stage: "Running...",
          mapsFound: 0,
          nppesFound: 0,
          sitesChecked: 0,
          sitesTotal: 0,
          sitesFailed: 0,
          emailsFound: 0,
          socialsFound: 0,
          dupesRemoved: 0,
          progressPct: 10,
        };
        if (evt.stage === "cache_hit") {
          return {
            ...base,
            stage: "Loaded from cache",
            emailsFound: evt.emails_found ?? base.emailsFound,
            dupesRemoved: evt.duplicates_removed ?? base.dupesRemoved,
            progressPct: 95,
          };
        }
        if (evt.stage === "sources_fetched") {
          return {
            ...base,
            stage: "Pulling listings",
            mapsFound: evt.maps_found ?? 0,
            nppesFound: evt.nppes_found ?? 0,
            progressPct: 24,
          };
        }
        if (evt.stage === "onsite_progress") {
          const total = Math.max(1, evt.sites_total ?? 1);
          const done = evt.sites_checked ?? 0;
          const phaseText =
            evt.phase === "search_websites"
              ? "Finding missing websites"
              : evt.phase === "directories"
                ? "Checking directories & socials"
                : evt.phase === "discovered_sites"
                  ? "Scraping discovered websites"
                  : "Scraping websites & emails";
          const pctBase =
            evt.phase === "directories" ? 64 : evt.phase === "search_websites" ? 48 : 26;
          return {
            ...base,
            stage: phaseText,
            sitesChecked: done,
            sitesTotal: evt.sites_total ?? 0,
            sitesFailed: evt.sites_failed ?? base.sitesFailed,
            emailsFound: evt.emails_found ?? 0,
            socialsFound: evt.socials_found ?? 0,
            progressPct: Math.min(82, pctBase + Math.round((done / total) * 20)),
          };
        }
        if (evt.stage === "dedupe") {
          return {
            ...base,
            stage: "Double-checking duplicates",
            dupesRemoved: evt.duplicates_removed ?? 0,
            emailsFound: evt.emails_found ?? base.emailsFound,
            progressPct: 92,
          };
        }
        if (evt.stage === "verify_progress") {
          return { ...base, stage: "Verifying matches", progressPct: 86 };
        }
        return base;
      });
    };

    try {
      const apiResponse = await discoverAllSourceLeadsStream(
        requestPayload,
        handleProgress,
        { signal: controller.signal }
      );

      if (controller.signal.aborted || stoppedByUserRef.current) {
        return;
      }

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
        warnings: apiResponse.warnings || [],
        leads: apiResponse.items,
      });
    } catch (err) {
      if (
        stoppedByUserRef.current ||
        controller.signal.aborted ||
        (err instanceof DOMException && err.name === "AbortError")
      ) {
        return;
      }
      const msg =
        err instanceof Error && err.message.trim()
          ? err.message
          : "Search failed. Check that the backend server is running.";
      console.error("[LeadX Search Error]", err);
      setSearchError(msg);
    } finally {
      if (abortControllerRef.current === controller) {
        abortControllerRef.current = null;
        setIsExtracting(false);
      }
    }
  };

  const filteredCatalog = CATEGORY_CATALOG.filter((c) =>
    c.toLowerCase().includes(categorySearch.trim().toLowerCase())
  );
  const filteredRegions = selectableRegions.filter(
    (r) =>
      r.name.toLowerCase().includes(stateSearch.trim().toLowerCase()) ||
      r.code.toLowerCase().includes(stateSearch.trim().toLowerCase())
  );

  return (
    <div className="space-y-5 max-w-6xl">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-2">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-zinc-900">Search practices</h1>
          <p className="mt-1 text-[13px] text-zinc-500">
            Target newly opened &amp; independent clinics across multi-state locations, filter out
            corporate chains, and verify direct lines via CMS NPPES + Google Maps.
          </p>
        </div>

        <button
          type="button"
          onClick={onOpenConnections}
          className="text-xs font-medium text-zinc-600 hover:text-zinc-900 underline decoration-zinc-300 underline-offset-4 self-start sm:self-auto whitespace-nowrap shrink-0"
        >
          Configure Maps &amp; AI keys
        </button>
      </div>

      {/* Outscraper-style Search Builder */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          runSearch(false);
        }}
        className="rounded-lg border border-zinc-200 bg-white p-5 space-y-4"
      >
        {/* Row 1: Categories Multi-Select + Quick Try Links */}
        <div className="space-y-1.5" ref={categoryBoxRef}>
          <div className="flex items-center justify-between">
            <label className="block text-xs font-medium text-zinc-700">
              Categories / Specialties
            </label>
            <span className="text-[11px] text-zinc-400">
              {selectedCategories.length} selected (max 4 fanned out per run)
            </span>
          </div>

          <div className="relative">
            <button
              type="button"
              onClick={() => {
                setIsCategoryMenuOpen((v) => !v);
                setIsLocationMenuOpen(false);
              }}
              aria-label="Select or enter categories"
              className="w-full rounded-md border border-zinc-300 bg-white px-3 py-2 text-left text-[13px] text-zinc-900 flex items-center justify-between gap-2 hover:border-zinc-400 focus:border-zinc-900 focus:outline-none"
            >
              <div className="flex flex-wrap items-center gap-1.5 min-w-0">
                {selectedCategories.map((cat) => (
                  <span
                    key={cat}
                    className="inline-flex items-center gap-1 rounded bg-zinc-100 border border-zinc-200 px-2 py-0.5 text-xs font-medium text-zinc-800"
                  >
                    <span>{cat}</span>
                    {selectedCategories.length > 1 && (
                      <span
                        role="button"
                        tabIndex={0}
                        onClick={(e) => {
                          e.stopPropagation();
                          toggleCategory(cat);
                        }}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" || e.key === " ") {
                            e.stopPropagation();
                            toggleCategory(cat);
                          }
                        }}
                        className="text-zinc-400 hover:text-zinc-800 cursor-pointer"
                        aria-label={`Remove ${cat}`}
                      >
                        <X className="h-3 w-3" />
                      </span>
                    )}
                  </span>
                ))}
              </div>
              <ChevronDown className="h-4 w-4 text-zinc-400 shrink-0" />
            </button>

            {isCategoryMenuOpen && (
              <div className="absolute left-0 right-0 z-30 mt-1 rounded-md border border-zinc-200 bg-white shadow-lg overflow-hidden">
                <div className="grid grid-cols-2 border-b border-zinc-200 text-xs font-medium">
                  <button
                    type="button"
                    onClick={() => setCategoryTab("categories")}
                    className={`py-2 text-center border-b-2 transition-colors ${
                      categoryTab === "categories"
                        ? "border-zinc-900 text-zinc-900 bg-zinc-50/70"
                        : "border-transparent text-zinc-500 hover:text-zinc-800"
                    }`}
                  >
                    Categories
                  </button>
                  <button
                    type="button"
                    onClick={() => setCategoryTab("groups")}
                    className={`py-2 text-center border-b-2 transition-colors ${
                      categoryTab === "groups"
                        ? "border-zinc-900 text-zinc-900 bg-zinc-50/70"
                        : "border-transparent text-zinc-500 hover:text-zinc-800"
                    }`}
                  >
                    Groups
                  </button>
                </div>

                {categoryTab === "categories" ? (
                  <div className="p-2.5 space-y-2">
                    <div className="flex items-center gap-2">
                      <div className="relative flex-1">
                        <Search className="absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-400" />
                        <input
                          type="text"
                          value={categorySearch}
                          onChange={(e) => setCategorySearch(e.target.value)}
                          placeholder="Search specialties..."
                          className="w-full rounded border border-zinc-200 py-1.5 pl-8 pr-2 text-xs text-zinc-900 focus:border-zinc-900 focus:outline-none"
                        />
                      </div>
                      <div className="flex items-center gap-1">
                        <input
                          type="text"
                          value={customKeywordInput}
                          onChange={(e) => setCustomKeywordInput(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") {
                              e.preventDefault();
                              addCustomCategory();
                            }
                          }}
                          placeholder="Add custom..."
                          className="w-32 rounded border border-zinc-200 py-1.5 px-2 text-xs text-zinc-900 focus:border-zinc-900 focus:outline-none"
                        />
                        <button
                          type="button"
                          onClick={addCustomCategory}
                          className="rounded border border-zinc-200 bg-zinc-50 px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-100"
                        >
                          Add
                        </button>
                      </div>
                    </div>

                    <div className="max-h-48 overflow-y-auto divide-y divide-zinc-100">
                      {filteredCatalog.map((cat) => {
                        const checked = selectedCategories.includes(cat);
                        return (
                          <label
                            key={cat}
                            className="flex items-center space-x-2.5 px-2 py-1.5 text-xs text-zinc-800 hover:bg-zinc-50 cursor-pointer"
                          >
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={() => toggleCategory(cat)}
                              className="rounded border-zinc-300 text-zinc-900 focus:ring-zinc-900"
                            />
                            <span>{cat}</span>
                          </label>
                        );
                      })}
                    </div>
                  </div>
                ) : (
                  <div className="p-2.5 space-y-1.5 max-h-56 overflow-y-auto">
                    {CATEGORY_GROUPS.map((grp) => (
                      <button
                        key={grp.name}
                        type="button"
                        onClick={() => {
                          setSelectedCategories(grp.items);
                          setIsCategoryMenuOpen(false);
                        }}
                        className="w-full rounded-md border border-zinc-200 px-3 py-2 text-left hover:bg-zinc-50 transition"
                      >
                        <div className="text-xs font-medium text-zinc-900">{grp.name}</div>
                        <div className="text-[11px] text-zinc-500 mt-0.5">
                          {grp.items.join(", ")}
                        </div>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2 text-[11px] text-zinc-500">
            <span>Try:</span>
            {QUICK_TRY_SPECIALTIES.map((preset) => (
              <button
                key={preset}
                type="button"
                onClick={() => setSelectedCategories([preset])}
                className={`underline underline-offset-2 transition-colors ${
                  selectedCategories.length === 1 && selectedCategories[0] === preset
                    ? "text-zinc-900 font-medium decoration-zinc-900"
                    : "text-zinc-600 hover:text-zinc-900 decoration-zinc-300"
                }`}
              >
                {preset}
              </button>
            ))}
          </div>
        </div>

        {/* Row 2: Locations (Country + Multi-State Selector + Cities + ZIPs + Office Size) */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-12 gap-3" ref={locationBoxRef}>
          <div className="lg:col-span-3">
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

          <div className="lg:col-span-3 relative">
            <label className="block text-xs font-medium text-zinc-700 mb-1">
              {regionPlural.charAt(0).toUpperCase() + regionPlural.slice(1)}
            </label>
            <button
              type="button"
              disabled={country === "ALL"}
              onClick={() => {
                setIsLocationMenuOpen((v) => !v);
                setIsCategoryMenuOpen(false);
              }}
              aria-label="Select states or regions"
              className="w-full rounded-md border border-zinc-300 bg-white py-1.5 px-2.5 text-left text-[13px] text-zinc-900 flex items-center justify-between hover:border-zinc-400 focus:border-zinc-900 focus:outline-none disabled:bg-zinc-50 disabled:text-zinc-400 disabled:cursor-not-allowed"
            >
              <span className="truncate text-zinc-900">
                {formatStatesButtonLabel()}
              </span>
              <ChevronDown className="h-3.5 w-3.5 text-zinc-400 shrink-0 ml-1" />
            </button>

            {isLocationMenuOpen && country !== "ALL" && (
              <div className="absolute left-0 right-0 sm:min-w-[260px] z-30 mt-1 rounded-md border border-zinc-200 bg-white shadow-lg p-2 space-y-2">
                <div className="relative">
                  <Search className="absolute left-2 top-2 h-3.5 w-3.5 text-zinc-400" />
                  <input
                    type="text"
                    value={stateSearch}
                    onChange={(e) => setStateSearch(e.target.value)}
                    placeholder={`Filter ${regionPlural}...`}
                    className="w-full rounded border border-zinc-200 py-1.5 pl-7 pr-2 text-xs text-zinc-900 focus:border-zinc-900 focus:outline-none"
                  />
                </div>

                <div className="flex items-center justify-between border-b border-zinc-100 pb-1.5 text-xs">
                  <button
                    type="button"
                    onClick={handleSelectAllStates}
                    className="font-medium text-zinc-800 hover:underline inline-flex items-center gap-1"
                  >
                    {isAllStatesSelected && <Check className="h-3 w-3 text-zinc-900" />}
                    <span>
                      {isAllStatesSelected
                        ? `All ${regionPlural} (click below to narrow)`
                        : "Select All"}
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedStates(["ALL"]);
                      setStateSearch("");
                    }}
                    className="text-zinc-500 hover:text-zinc-900 font-medium"
                  >
                    Reset
                  </button>
                </div>

                <div className="max-h-52 overflow-y-auto space-y-0.5">
                  {filteredRegions.map((st) => {
                    const checked = !selectedStates.includes("ALL") && selectedStates.includes(st.code);
                    return (
                      <label
                        key={st.code}
                        className="flex items-center justify-between space-x-2 px-1.5 py-1 rounded text-xs text-zinc-800 hover:bg-zinc-50 cursor-pointer group"
                      >
                        <span className="flex items-center space-x-2 min-w-0">
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => {
                              if (selectedStates.includes("ALL")) {
                                setSelectedStates([st.code]);
                              } else {
                                toggleStateCode(st.code);
                              }
                            }}
                            className="rounded border-zinc-300 text-zinc-900 focus:ring-zinc-900"
                          />
                          <span className="truncate">{st.name}</span>
                        </span>
                        {!selectedStates.includes("ALL") && selectedStates.length > 1 && (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.preventDefault();
                              e.stopPropagation();
                              setSelectedStates([st.code]);
                            }}
                            className="opacity-0 group-hover:opacity-100 text-[10px] font-medium text-zinc-500 hover:text-zinc-900 px-1"
                          >
                            Only
                          </button>
                        )}
                      </label>
                    );
                  })}
                </div>
              </div>
            )}
          </div>

          <div className="lg:col-span-2">
            <label className="block text-xs font-medium text-zinc-700 mb-1">City / cities</label>
            <input
              type="text"
              placeholder={country === "CA" ? "Toronto, Ottawa" : "Chicago, Evanston"}
              value={city}
              onChange={(e) => setCity(e.target.value)}
              className="w-full rounded-md border border-zinc-300 bg-white py-1.5 px-2.5 text-[13px] text-zinc-900 placeholder-zinc-400 focus:border-zinc-900 focus:outline-none"
            />
          </div>

          <div className="lg:col-span-2">
            <label className="block text-xs font-medium text-zinc-700 mb-1">
              ZIP / postal batch
            </label>
            <input
              type="text"
              placeholder={country === "US" ? "60601, 60611" : "Postal codes"}
              maxLength={80}
              value={postalCode}
              onChange={(e) => setPostalCode(e.target.value)}
              className="w-full rounded-md border border-zinc-300 bg-white py-1.5 px-2.5 text-[13px] text-zinc-900 placeholder-zinc-400 focus:border-zinc-900 focus:outline-none"
            />
          </div>

          <div className="lg:col-span-2">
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

        {/* Row 3: Maximum Results Limit, All Available, & New-Clinic / Chain Filters */}
        <div className="rounded-md border border-zinc-200 bg-zinc-50/70 px-3.5 py-3 flex flex-col lg:flex-row lg:items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-3 text-xs">
            <div className="flex items-center space-x-2">
              <label className="font-medium text-zinc-700" htmlFor="max-results-input">
                Max results
              </label>
              <input
                id="max-results-input"
                type="number"
                min={1}
                max={500}
                step={1}
                disabled={allAvailable}
                value={allAvailable ? "500" : limitInput}
                onChange={(e) => setLimitInput(e.target.value)}
                onBlur={() => setLimitInput(String(resolveEffectiveLimit()))}
                className="w-20 rounded border border-zinc-300 bg-white px-2 py-1 text-xs font-medium text-zinc-900 tabular-nums disabled:bg-zinc-100 disabled:text-zinc-400 focus:border-zinc-900 focus:outline-none"
              />
              <label className="inline-flex items-center space-x-1.5 cursor-pointer text-zinc-700">
                <input
                  type="checkbox"
                  checked={allAvailable}
                  onChange={(e) => setAllAvailable(e.target.checked)}
                  className="rounded border-zinc-300 text-zinc-900 focus:ring-zinc-900"
                />
                <span>All available</span>
              </label>
            </div>

            <span className="hidden sm:inline text-zinc-300">|</span>

            <select
              value={maxReviewsOption}
              onChange={(e) => setMaxReviewsOption(e.target.value)}
              aria-label="Maximum Google reviews"
              className="rounded border border-zinc-300 bg-white py-1 px-2 text-xs font-medium text-zinc-700"
            >
              <option value="any">Reviews: Any</option>
              <option value="0">Reviews: 0 / None</option>
              <option value="10">Reviews: &le; 10</option>
              <option value="20">Reviews: &le; 20 (Newer)</option>
              <option value="50">Reviews: &le; 50</option>
            </select>

            <select
              value={lineFilter}
              onChange={(e) => setLineFilter(e.target.value as any)}
              aria-label="Phone connectivity filter"
              className="rounded border border-zinc-300 bg-white py-1 px-2 text-xs font-medium text-zinc-700 whitespace-nowrap shrink-0"
            >
              <option value="any">Lines: All</option>
              <option value="verified_direct">Lines: Verified direct only</option>
              <option value="likely_direct">Lines: Likely / verified direct</option>
              <option value="direct_local">Lines: Direct (legacy compat)</option>
              <option value="new_small_direct">Lines: New / small + direct</option>
            </select>
          </div>

          <div className="flex flex-wrap items-center gap-3 text-xs text-zinc-700">
            <label className="inline-flex items-center space-x-1.5 cursor-pointer">
              <input
                type="checkbox"
                checked={excludeChains}
                onChange={(e) => setExcludeChains(e.target.checked)}
                className="rounded border-zinc-300 text-zinc-900 focus:ring-zinc-900"
              />
              <ShieldBan className="h-3.5 w-3.5 text-zinc-500" />
              <span>Exclude chains</span>
            </label>
            {excludeChains && (
              <button
                type="button"
                onClick={() => setShowBrandEditor((v) => !v)}
                className="text-[11px] text-zinc-500 hover:text-zinc-900 underline decoration-zinc-300"
              >
                {showBrandEditor ? "Hide brands" : "Edit brands"}
              </button>
            )}

            <label
              className="inline-flex items-center space-x-1.5 cursor-pointer"
              title="Collapse multiple branches sharing the same authorized medical director & city/domain"
            >
              <input
                type="checkbox"
                checked={dedupeSharedDirectors}
                onChange={(e) => setDedupeSharedDirectors(e.target.checked)}
                className="rounded border-zinc-300 text-zinc-900 focus:ring-zinc-900"
              />
              <span>Collapse shared directors</span>
            </label>
          </div>
        </div>

        {excludeChains && showBrandEditor && (
          <div className="rounded-md border border-zinc-200 bg-white px-3 py-2 flex flex-col sm:flex-row sm:items-center gap-2 text-xs">
            <span className="font-medium text-zinc-700 shrink-0">Excluded chain keywords:</span>
            <input
              type="text"
              value={customExcludedBrands}
              onChange={(e) => setCustomExcludedBrands(e.target.value)}
              placeholder="Concentra, GoHealth, CityMD, FastMed, AFC, Advocate, OSF..."
              className="flex-1 rounded border border-zinc-300 px-2 py-1 text-xs text-zinc-800 focus:border-zinc-900 focus:outline-none"
            />
          </div>
        )}

        {/* Footer Controls */}
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 pt-2 border-t border-zinc-100">
          <div className="flex flex-wrap items-center gap-4 text-xs text-zinc-700">
            <label
              className={`inline-flex items-center space-x-1.5 ${
                !mapsKeyAvailable ? "opacity-60" : "cursor-pointer"
              }`}
              title={
                !mapsKeyAvailable
                  ? "Add a Google Maps API key in API Keys to enable Places searches"
                  : ""
              }
            >
              <input
                type="checkbox"
                checked={scrapeGoogleMaps && mapsKeyAvailable}
                disabled={!mapsKeyAvailable}
                onChange={(e) => setScrapeGoogleMaps(e.target.checked)}
                className="rounded border-zinc-300 text-zinc-900 focus:ring-zinc-900"
              />
              <span>Google Maps</span>
              {!mapsKeyAvailable && (
                <button
                  type="button"
                  onClick={onOpenConnections}
                  className="text-[11px] text-zinc-600 hover:text-zinc-900 underline decoration-zinc-300"
                >
                  Setup
                </button>
              )}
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

          <div className="flex flex-wrap items-center gap-2">
            {batchTargetCount > 1 && (
              <span className="rounded bg-zinc-100 border border-zinc-200 px-2 py-1 text-[11px] font-medium text-zinc-700 tabular-nums">
                Batch: {batchTargetCount} targets
              </span>
            )}
            <label
              title="Launch via persistent /research/runs job so multi-state 200-500 lead sweeps keep running if you switch or close this tab, and can be paused or resumed anytime."
              className="inline-flex items-center space-x-1.5 rounded-md border border-zinc-200 bg-zinc-50 px-2.5 py-1.5 text-xs text-zinc-700 cursor-pointer hover:bg-zinc-100"
            >
              <input
                type="checkbox"
                checked={backgroundMode}
                disabled={isExtracting}
                onChange={(e) => setBackgroundMode(e.target.checked)}
                className="rounded border-zinc-300 text-zinc-900 focus:ring-zinc-900"
              />
              <span>Run in background (resumable)</span>
            </label>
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

            {isExtracting ? (
              <>
                <button
                  type="button"
                  disabled
                  className="rounded-md bg-zinc-200 px-3 py-1.5 text-xs font-medium text-zinc-600 cursor-not-allowed"
                >
                  {activeBgRun ? "Running in background..." : "Scraping..."}
                </button>
                {activeBgRun && (
                  <button
                    type="button"
                    disabled={bgControlBusy}
                    onClick={() => void handleBackgroundControl("pause")}
                    aria-label="Pause background run"
                    className="inline-flex items-center space-x-1 rounded-md border border-zinc-300 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-800 hover:bg-zinc-50 disabled:opacity-50"
                  >
                    <Pause className="h-3 w-3" />
                    <span>Pause</span>
                  </button>
                )}
                <button
                  type="button"
                  disabled={bgControlBusy}
                  onClick={handleStopSearch}
                  aria-label="Stop scraping"
                  className="inline-flex items-center space-x-1.5 rounded-md bg-rose-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-rose-700 transition-colors disabled:opacity-50"
                >
                  <Square className="h-3 w-3 fill-current" />
                  <span>{activeBgRun ? "Cancel" : "Stop"}</span>
                </button>
              </>
            ) : (
              <button
                type="submit"
                disabled={activeSourcesCount === 0}
                className="rounded-md bg-zinc-900 px-4 py-1.5 text-xs font-medium text-white hover:bg-zinc-800 disabled:opacity-50 transition-colors"
              >
                {backgroundMode ? "Run in background" : "Search"}
              </button>
            )}
          </div>
        </div>

        {!isExtracting &&
          !(cmsNpiActive && (country === "US" || country === "ALL")) &&
          !mapsKeyAvailable && (
            <div className="rounded-md border border-amber-200 bg-amber-50/70 px-3.5 py-2 flex flex-wrap items-center justify-between gap-2 text-xs text-amber-900">
              <span>
                Connect <strong>CMS NPPES</strong> or <strong>Google Maps Places API</strong> to
                scrape live healthcare practices.
              </span>
              <button
                type="button"
                onClick={onOpenConnections}
                className="rounded border border-amber-300 bg-white px-2.5 py-1 text-[11px] font-medium text-amber-900 hover:bg-amber-100"
              >
                Setup API Keys
              </button>
            </div>
          )}

        {/* Live Numbers Counter Strip with progress bar, elapsed timer, and single Stop button */}
        {isExtracting && liveCounters && (
          <div className="rounded-md border border-zinc-200 bg-zinc-50 px-3.5 py-2.5 space-y-2 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium text-zinc-800">{liveCounters.stage}</span>
                <span className="text-[11px] text-zinc-500 tabular-nums">
                  {elapsedSec.toFixed(1)}s elapsed
                </span>
                {activeBgRun && (
                  <span className="rounded bg-emerald-50 border border-emerald-200 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700">
                    Background job &middot; safe to switch or close tab
                  </span>
                )}
              </div>
              <div className="flex flex-wrap items-center gap-3.5 tabular-nums text-zinc-600">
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
                {liveCounters.sitesFailed > 0 && (
                  <span className="text-amber-700">
                    Failed: <strong>{liveCounters.sitesFailed}</strong>
                  </span>
                )}
                <span>
                  Emails: <strong className="text-zinc-900">{liveCounters.emailsFound}</strong>
                </span>
                <span>
                  Socials: <strong className="text-zinc-900">{liveCounters.socialsFound}</strong>
                </span>
                <span>
                  Dupes removed:{" "}
                  <strong className="text-zinc-900">{liveCounters.dupesRemoved}</strong>
                </span>
              </div>
            </div>
            <div className="h-1.5 w-full rounded-full bg-zinc-200 overflow-hidden">
              <div
                className="h-full bg-zinc-900 transition-all duration-300"
                style={{ width: `${Math.max(4, Math.min(100, liveCounters.progressPct))}%` }}
              />
            </div>
          </div>
        )}

        {/* Paused Background Run Banner (Resumable) */}
        {!isExtracting && activeBgRun && activeBgRun.status === "paused" && liveCounters && (
          <div className="rounded-md border border-amber-200 bg-amber-50/70 px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs text-amber-950">
            <div className="flex flex-wrap items-center gap-2 tabular-nums">
              <span className="font-medium">Background job paused:</span>
              <span>{activeBgRun.query_summary}</span>
              <span className="text-amber-800">
                (Maps: {liveCounters.mapsFound} &middot; NPPES: {liveCounters.nppesFound} &middot;
                Sites: {liveCounters.sitesChecked}/{liveCounters.sitesTotal})
              </span>
            </div>
            <div className="flex items-center space-x-2">
              <button
                type="button"
                disabled={bgControlBusy}
                onClick={() => void handleBackgroundControl("resume")}
                className="inline-flex items-center space-x-1 rounded border border-zinc-300 bg-white px-2.5 py-1 text-[11px] font-medium text-zinc-900 hover:bg-zinc-50 disabled:opacity-50"
              >
                <Play className="h-3 w-3" />
                <span>Resume</span>
              </button>
              <button
                type="button"
                disabled={bgControlBusy}
                onClick={() => void handleBackgroundControl("cancel")}
                className="rounded border border-rose-200 bg-white px-2.5 py-1 text-[11px] font-medium text-rose-700 hover:bg-rose-50 disabled:opacity-50"
              >
                Cancel
              </button>
            </div>
          </div>
        )}

        {!isExtracting && searchError && (
          <div className="rounded-md border border-rose-200 bg-rose-50 px-3.5 py-2 flex items-center justify-between gap-2 text-xs text-rose-900">
            <span>
              <strong>Search failed:</strong> {searchError}
            </span>
            <button
              type="button"
              onClick={() => setSearchError(null)}
              aria-label="Dismiss search error"
              className="text-rose-700 hover:text-rose-900"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        {!isExtracting && stopSummary && (
          <div className="rounded-md border border-amber-200 bg-amber-50/70 px-3.5 py-2 flex items-center justify-between gap-2 text-xs text-amber-900">
            <div className="flex flex-wrap items-center gap-2 tabular-nums">
              <span className="font-medium">Scraping stopped</span>
              <span className="text-amber-700">
                ({stopSummary.stage} &middot; Maps: {stopSummary.mapsFound} &middot; NPPES:{" "}
                {stopSummary.nppesFound} &middot; Sites: {stopSummary.sitesChecked}/
                {stopSummary.sitesTotal})
              </span>
            </div>
            <button
              type="button"
              onClick={() => setStopSummary(null)}
              aria-label="Dismiss stop notice"
              className="text-amber-700 hover:text-amber-900"
            >
              <X className="h-3.5 w-3.5" />
            </button>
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

          {completedJob.warnings && completedJob.warnings.length > 0 && (
            <div className="border-b border-amber-200 bg-amber-50/70 px-4 py-2 flex flex-wrap items-center justify-between gap-2 text-[11px] text-amber-800">
              <span>{completedJob.warnings.join(" ")}</span>
              {completedJob.count === 0 && (
                <button
                  type="button"
                  onClick={onOpenConnections}
                  className="rounded border border-amber-300 bg-white px-2 py-0.5 text-[11px] font-medium text-amber-900 hover:bg-amber-100 shrink-0"
                >
                  Open API Keys
                </button>
              )}
            </div>
          )}

          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-zinc-200 text-left text-xs">
              <thead className="bg-zinc-50/50 text-[11px] font-medium uppercase tracking-wider text-zinc-500">
                <tr>
                  <th className="px-4 py-2.5">Facility</th>
                  <th className="px-4 py-2.5">Provider</th>
                  <th className="px-4 py-2.5">Phone &amp; Email</th>
                  <th className="px-4 py-2.5">Address &amp; Signals</th>
                  <th className="px-4 py-2.5">Users</th>
                  <th className="px-4 py-2.5">Reviews</th>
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
                        {lead.is_demo_data && (
                          <span className="rounded bg-amber-50 border border-amber-200 px-1.5 py-0.5 text-[10px] font-medium text-amber-800">
                            Demo
                          </span>
                        )}
                        {lead.is_newly_opened && (
                          <span
                            title={
                              lead.confirmed_opening_date
                                ? `Confirmed opened ${lead.confirmed_opening_date}`
                                : lead.organization_npi_enumeration_date
                                  ? `Org NPI ${lead.organization_npi_enumeration_date}`
                                  : lead.enumeration_date
                                    ? `NPI enumerated ${lead.enumeration_date}`
                                    : "Newly opened clinic signal"
                            }
                            className="rounded bg-emerald-50 border border-emerald-200 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700"
                          >
                            {lead.recency_confidence === "confirmed" ? "New (Confirmed)" : "New (Est.)"}
                          </span>
                        )}
                        {formatOwnershipLabel(lead.ownership_type) && (
                          <span className="rounded bg-zinc-100 px-1.5 py-0.5 text-[10px] text-zinc-600">
                            {formatOwnershipLabel(lead.ownership_type)}
                          </span>
                        )}
                        {lead.website_footprint === "none" && (
                          <span className="rounded bg-zinc-100 px-1.5 py-0.5 text-[10px] text-zinc-500">
                            No site
                          </span>
                        )}
                        {lead.website_footprint === "minimal_booking" && (
                          <span className="rounded bg-amber-50 px-1.5 py-0.5 text-[10px] text-amber-700">
                            Minimal site
                          </span>
                        )}
                      </div>
                      {lead.enumeration_date && (
                        <div className="text-[10px] font-normal text-zinc-400 mt-0.5">
                          NPI {lead.enumeration_date}
                        </div>
                      )}
                      {lead.domain_registered_date && (
                        <div className="text-[10px] font-normal text-zinc-400 mt-0.5">
                          Domain {lead.domain_registered_date.slice(0, 4)}
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-2.5 text-zinc-600">{lead.provider_name || "—"}</td>
                    <td className="px-4 py-2.5 text-zinc-700">
                      <div className="flex items-center space-x-1.5 tabular-nums whitespace-nowrap">
                        <span>{lead.primary_phone || "—"}</span>
                        {(() => {
                          const phoneBadge = getPhoneBadgeMeta(lead.phone_type);
                          if (!phoneBadge) return null;
                          return (
                            <span
                              title={lead.phone_type_note || phoneBadge.label}
                              className={`rounded px-1 text-[9px] font-medium ${phoneBadge.toneClass}`}
                            >
                              {phoneBadge.label}
                            </span>
                          );
                        })()}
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
                      <div>{lead.address || `${lead.city || ""}, ${lead.state || ""}`}</div>
                      <div className="flex flex-wrap gap-2 text-[10px] text-zinc-400">
                        {(lead.address_provider_density ?? 1) > 1 && (
                          <span>{lead.address_provider_density} at addr</span>
                        )}
                        {(lead.shared_director_count ?? 1) > 1 && (
                          <span className="text-amber-700">
                            Director x{lead.shared_director_count}
                          </span>
                        )}
                        {lead.booking_cta_found && <span>Booking CTA</span>}
                      </div>
                    </td>
                    <td className="px-4 py-2.5 text-zinc-700 tabular-nums">
                      {lead.users_count ?? lead.provider_count ?? 1}
                    </td>
                    <td className="px-4 py-2.5 text-zinc-700 tabular-nums whitespace-nowrap">
                      {lead.google_rating !== null && lead.google_rating !== undefined
                        ? lead.google_reviews_count !== null && lead.google_reviews_count !== undefined
                          ? `${lead.google_rating} (${lead.google_reviews_count})`
                          : `${lead.google_rating} (unknown)`
                        : lead.google_reviews_count === 0
                          ? "0 reviews (verified)"
                          : "Reviews unknown"}
                    </td>
                    <td className="px-4 py-2.5 text-zinc-900 font-medium tabular-nums">
                      <div>{Math.round(lead.lead_score ?? 0)}</div>
                      {(lead.verification_score !== null && lead.verification_score !== undefined) ||
                      (lead.rcm_opportunity_score !== null && lead.rcm_opportunity_score !== undefined) ? (
                        <div className="text-[10px] font-normal text-zinc-500 whitespace-nowrap">
                          {lead.verification_score !== null && lead.verification_score !== undefined
                            ? `V:${Math.round(lead.verification_score)}`
                            : ""}
                          {lead.verification_score != null && lead.rcm_opportunity_score != null ? " · " : ""}
                          {lead.rcm_opportunity_score !== null && lead.rcm_opportunity_score !== undefined
                            ? `RCM:${Math.round(lead.rcm_opportunity_score)}`
                            : ""}
                        </div>
                      ) : null}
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
