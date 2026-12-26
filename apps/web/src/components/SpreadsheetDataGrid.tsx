"use client";

import React, { useEffect, useMemo, useState } from "react";
import {
  Search,
  Download,
  Sliders,
  Copy,
  Check,
  Sparkles,
  Send,
  BookmarkPlus,
  X,
  GitMerge,
  MessageSquare,
} from "lucide-react";
import {
  DuplicatePairPreview,
  Practice,
  downloadExcelReport,
  exportLeadsToWebhook,
  exportToCsv,
  previewDuplicateLeads,
  safeExternalHref,
} from "../lib/api";
import { ExportColumnModal } from "./ExportColumnModal";
import { getPhoneBadgeMeta, formatOwnershipLabel } from "../lib/leadBadges";

interface SpreadsheetDataGridProps {
  practices: Practice[];
  onSelectPractice: (practice: Practice) => void;
  onUpdateOutreachStatus: (id: string, status: Practice["outreach_status"]) => void;
  onUpdateLeadCrm?: (
    id: string,
    patch: {
      outreach_status?: Practice["outreach_status"];
      crm_notes?: string;
      crm_tags?: string[];
      follow_up_date?: string;
    }
  ) => Promise<void> | void;
  onEnrichLead?: (id: string) => Promise<void>;
  onDeduplicate: () => void;
  onApplyMerge?: (merged: Practice[], removedCount: number) => Promise<void> | void;
  onClearAll?: () => void;
  onNotify?: (msg: string) => void;
}

interface FilterPreset {
  id: string;
  label: string;
  searchTerm: string;
  selectedSpecialty: string;
  selectedOutreach: string;
  connectivityFilter: "ALL" | "DIRECT" | "NEW_SMALL";
  maxReviewsFilter: string;
  sortBy: "score" | "reviews_asc" | "newest_npi";
  hideChains: boolean;
  hasEmailOnly: boolean;
}

const PRESETS_STORAGE_KEY = "leadx_saved_filter_views";
const WEBHOOK_STORAGE_KEY = "leadx_webhook_export_url";
const QUICK_CRM_TAGS = ["Cold", "Warm", "Hot", "Do Not Contact"];

const MERGE_FIELDS: Array<{ key: keyof Practice; label: string }> = [
  { key: "facility_name", label: "Facility name" },
  { key: "provider_name", label: "Provider" },
  { key: "primary_phone", label: "Phone" },
  { key: "primary_email", label: "Email" },
  { key: "address", label: "Address" },
  { key: "npi", label: "NPI" },
  { key: "website_url", label: "Website" },
  { key: "specialty", label: "Specialty" },
];

const CLIENT_CHAIN_REGEX =
  /\b(concentra|gohealth|citymd|fastmed|afc|advocate|osf|minuteclinic|cvs|walgreens|optum|medexpress|nextcare|hca)\b|american family care|aspen dental|heartland dental|one medical|villagemd|carbon health|physicians immediate care|kaiser permanente|northwestern medicine/i;

export const SpreadsheetDataGrid: React.FC<SpreadsheetDataGridProps> = ({
  practices,
  onSelectPractice,
  onUpdateOutreachStatus,
  onUpdateLeadCrm,
  onEnrichLead,
  onDeduplicate,
  onApplyMerge,
  onClearAll,
  onNotify,
}) => {
  const [searchTerm, setSearchTerm] = useState("");
  const [selectedSpecialty, setSelectedSpecialty] = useState("ALL");
  const [selectedOutreach, setSelectedOutreach] = useState("ALL");
  const [connectivityFilter, setConnectivityFilter] = useState<"ALL" | "DIRECT" | "NEW_SMALL">(
    "ALL"
  );
  const [maxReviewsFilter, setMaxReviewsFilter] = useState<string>("ANY");
  const [sortBy, setSortBy] = useState<"score" | "reviews_asc" | "newest_npi">("score");
  const [hideChains, setHideChains] = useState(false);
  const [hasEmailOnly, setHasEmailOnly] = useState(false);
  const [isColumnModalOpen, setIsColumnModalOpen] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [enrichingId, setEnrichingId] = useState<string | null>(null);

  // Saved Filter Presets
  const [presets, setPresets] = useState<FilterPreset[]>([]);
  const [showSavePreset, setShowSavePreset] = useState(false);
  const [newPresetLabel, setNewPresetLabel] = useState("");

  // Duplicate Side-by-Side Merge Preview
  const [mergeLoading, setMergeLoading] = useState(false);
  const [mergePairs, setMergePairs] = useState<DuplicatePairPreview[] | null>(null);
  const [mergeChoices, setMergeChoices] = useState<Record<string, Record<string, "a" | "b">>>({});
  const [skipPairIds, setSkipPairIds] = useState<Set<string>>(new Set());

  // Webhook Export Modal
  const [isWebhookOpen, setIsWebhookOpen] = useState(false);
  const [webhookUrl, setWebhookUrl] = useState("");
  const [webhookBusy, setWebhookBusy] = useState(false);
  const [webhookResult, setWebhookResult] = useState<{ ok: boolean; message: string } | null>(null);

  // Lightweight CRM Editor Modal
  const [crmLead, setCrmLead] = useState<Practice | null>(null);
  const [crmNotes, setCrmNotes] = useState("");
  const [crmTags, setCrmTags] = useState<string[]>([]);
  const [crmDate, setCrmDate] = useState("");
  const [crmStatus, setCrmStatus] = useState<Practice["outreach_status"]>("new");
  const [crmSaving, setCrmSaving] = useState(false);

  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(PRESETS_STORAGE_KEY);
      if (saved) setPresets(JSON.parse(saved));
      const hook = window.localStorage.getItem(WEBHOOK_STORAGE_KEY);
      if (hook) setWebhookUrl(hook);
    } catch {
      // Ignore storage unavailable
    }
  }, []);

  const persistPresets = (next: FilterPreset[]) => {
    setPresets(next);
    try {
      window.localStorage.setItem(PRESETS_STORAGE_KEY, JSON.stringify(next));
    } catch {
      // Ignore storage unavailable
    }
  };

  const specialties = useMemo(
    () => [
      "ALL",
      ...Array.from(new Set(practices.map((p) => p.specialty || "General"))).filter(Boolean),
    ],
    [practices]
  );

  const filtered = useMemo(
    () =>
      practices
        .filter((p) => {
          const s = searchTerm.toLowerCase();
          const matchSearch =
            !searchTerm ||
            p.name.toLowerCase().includes(s) ||
            p.facility_name?.toLowerCase().includes(s) ||
            p.provider_name?.toLowerCase().includes(s) ||
            p.address?.toLowerCase().includes(s) ||
            p.postal_code?.includes(s) ||
            p.specialty?.toLowerCase().includes(s) ||
            p.city?.toLowerCase().includes(s) ||
            p.state?.toLowerCase().includes(s) ||
            p.npi?.includes(s) ||
            p.primary_phone?.includes(s);

          const matchSpec =
            selectedSpecialty === "ALL" ||
            (p.specialty || "General").toLowerCase() === selectedSpecialty.toLowerCase();

          const currentStatus = p.outreach_status || "new";
          const matchOutreach = selectedOutreach === "ALL" || currentStatus === selectedOutreach;

          const users = p.users_count ?? p.provider_count ?? 1;
          const isDirectLine =
            p.phone_type === "verified_direct" ||
            p.phone_type === "likely_direct" ||
            p.phone_type === "direct_local";
          const matchConnectivity =
            connectivityFilter === "ALL" ||
            (connectivityFilter === "DIRECT" && isDirectLine) ||
            (connectivityFilter === "NEW_SMALL" &&
              isDirectLine &&
              (p.is_newly_opened || users <= 5));

          const reviewsCount = p.google_reviews_count;
          let matchReviews = true;
          if (maxReviewsFilter === "NONE") {
            matchReviews = reviewsCount === 0;
          } else if (maxReviewsFilter !== "ANY") {
            const cap = Number(maxReviewsFilter);
            matchReviews =
              reviewsCount !== null && reviewsCount !== undefined && reviewsCount <= cap;
          }

          const isChain =
            Boolean(p.chain_matched) ||
            CLIENT_CHAIN_REGEX.test(
              `${p.facility_name || p.name} ${p.legal_name || ""} ${p.website_url || ""}`
            );
          const matchChain = !hideChains || !isChain;
          const matchEmail = !hasEmailOnly || Boolean(p.primary_email);

          return (
            matchSearch &&
            matchSpec &&
            matchOutreach &&
            matchConnectivity &&
            matchReviews &&
            matchChain &&
            matchEmail
          );
        })
        .sort((a, b) => {
          if (sortBy === "reviews_asc") {
            const ra = a.google_reviews_count ?? Number.MAX_SAFE_INTEGER;
            const rb = b.google_reviews_count ?? Number.MAX_SAFE_INTEGER;
            if (ra !== rb) return ra - rb;
            return (b.lead_score ?? 0) - (a.lead_score ?? 0);
          }
          if (sortBy === "newest_npi") {
            const da = a.enumeration_date || "0000-00-00";
            const db = b.enumeration_date || "0000-00-00";
            if (da !== db) return db.localeCompare(da);
            return (b.lead_score ?? 0) - (a.lead_score ?? 0);
          }
          return (b.lead_score ?? 0) - (a.lead_score ?? 0);
        }),
    [
      practices,
      searchTerm,
      selectedSpecialty,
      selectedOutreach,
      connectivityFilter,
      maxReviewsFilter,
      hideChains,
      hasEmailOnly,
      sortBy,
    ]
  );

  const hasActiveFilters = Boolean(
    searchTerm ||
      selectedSpecialty !== "ALL" ||
      connectivityFilter !== "ALL" ||
      maxReviewsFilter !== "ANY" ||
      sortBy !== "score" ||
      selectedOutreach !== "ALL" ||
      hideChains ||
      hasEmailOnly
  );

  const handleSavePreset = () => {
    const clean = newPresetLabel.trim();
    if (!clean) return;
    const preset: FilterPreset = {
      id: `view_${Date.now()}`,
      label: clean,
      searchTerm,
      selectedSpecialty,
      selectedOutreach,
      connectivityFilter,
      maxReviewsFilter,
      sortBy,
      hideChains,
      hasEmailOnly,
    };
    persistPresets([...presets, preset]);
    setNewPresetLabel("");
    setShowSavePreset(false);
    onNotify?.(`Saved view "${clean}"`);
  };

  const applyPreset = (preset: FilterPreset) => {
    setSearchTerm(preset.searchTerm);
    setSelectedSpecialty(preset.selectedSpecialty);
    setSelectedOutreach(preset.selectedOutreach);
    setConnectivityFilter(preset.connectivityFilter);
    setMaxReviewsFilter(preset.maxReviewsFilter);
    setSortBy(preset.sortBy);
    setHideChains(preset.hideChains);
    setHasEmailOnly(preset.hasEmailOnly);
  };

  const handleOpenDuplicatePreview = async () => {
    if (!onApplyMerge) {
      onDeduplicate();
      return;
    }
    setMergeLoading(true);
    try {
      const preview = await previewDuplicateLeads(practices);
      if (preview.pairs.length === 0) {
        onNotify?.("No duplicates found (double-validation passed)");
        return;
      }
      const initialChoices: Record<string, Record<string, "a" | "b">> = {};
      for (const pair of preview.pairs) {
        const pick: Record<string, "a" | "b"> = {};
        for (const f of MERGE_FIELDS) {
          const valA = pair.primary[f.key];
          const valB = pair.duplicate[f.key];
          // Prefer Maps phone or non-empty field automatically
          if (!valA && valB) {
            pick[String(f.key)] = "b";
          } else if (
            f.key === "npi" &&
            (!valA || valA === "Unmatched") &&
            valB &&
            valB !== "Unmatched"
          ) {
            pick[String(f.key)] = "b";
          } else {
            pick[String(f.key)] = "a";
          }
        }
        initialChoices[pair.pair_id] = pick;
      }
      setMergeChoices(initialChoices);
      setSkipPairIds(new Set());
      setMergePairs(preview.pairs);
    } catch (err) {
      onNotify?.(err instanceof Error ? err.message : "Could not preview duplicates");
    } finally {
      setMergeLoading(false);
    }
  };

  const handleConfirmMerge = async () => {
    if (!mergePairs || !onApplyMerge) return;
    const byId = new Map<string, Practice>(practices.map((p) => [p.id, { ...p }]));
    const removedIds = new Set<string>();
    let removedCount = 0;

    for (const pair of mergePairs) {
      if (skipPairIds.has(pair.pair_id)) continue;
      const target = byId.get(pair.primary.id);
      const source = byId.get(pair.duplicate.id);
      if (!target || !source || removedIds.has(source.id)) continue;
      const picks = mergeChoices[pair.pair_id] || {};
      const merged: Practice = { ...target };
      for (const f of MERGE_FIELDS) {
        const k = String(f.key);
        if (picks[k] === "b") {
          (merged as any)[k] = (source as any)[k];
        }
      }
      merged.emails = Array.from(
        new Set([...(target.emails || []), ...(source.emails || [])])
      );
      if (!merged.primary_email && merged.emails.length > 0) {
        merged.primary_email = merged.emails[0];
      }
      byId.set(target.id, merged);
      removedIds.add(source.id);
      removedCount += 1;
    }

    const nextList = practices
      .filter((p) => !removedIds.has(p.id))
      .map((p) => byId.get(p.id) || p);
    setMergePairs(null);
    await onApplyMerge(nextList, removedCount);
  };

  const handleSendWebhook = async () => {
    const clean = webhookUrl.trim();
    if (!clean) return;
    setWebhookBusy(true);
    setWebhookResult(null);
    try {
      try {
        window.localStorage.setItem(WEBHOOK_STORAGE_KEY, clean);
      } catch {
        // Ignore storage unavailable
      }
      const res = await exportLeadsToWebhook(clean, filtered);
      setWebhookResult({ ok: res.ok, message: res.message });
      if (res.ok) onNotify?.(res.message);
    } catch (err) {
      setWebhookResult({
        ok: false,
        message: err instanceof Error ? err.message : "Webhook export failed.",
      });
    } finally {
      setWebhookBusy(false);
    }
  };

  const openCrmEditor = (e: React.MouseEvent, practice: Practice) => {
    e.stopPropagation();
    setCrmLead(practice);
    setCrmStatus(practice.outreach_status || "new");
    setCrmNotes(practice.crm_notes || "");
    setCrmTags(practice.crm_tags || []);
    setCrmDate(practice.follow_up_date || "");
  };

  const handleSaveCrm = async () => {
    if (!crmLead || !onUpdateLeadCrm) return;
    setCrmSaving(true);
    try {
      await onUpdateLeadCrm(crmLead.id, {
        outreach_status: crmStatus,
        crm_notes: crmNotes,
        crm_tags: crmTags,
        follow_up_date: crmDate,
      });
      setCrmLead(null);
    } finally {
      setCrmSaving(false);
    }
  };

  const handleRowEnrich = async (e: React.MouseEvent, practiceId: string) => {
    e.stopPropagation();
    if (!onEnrichLead) return;
    setEnrichingId(practiceId);
    try {
      await onEnrichLead(practiceId);
    } finally {
      setEnrichingId(null);
    }
  };

  const handleCopyContact = (e: React.MouseEvent, practice: Practice) => {
    e.stopPropagation();
    const line = [
      practice.facility_name || practice.name,
      practice.provider_name,
      practice.primary_phone,
      practice.primary_email,
      practice.address || `${practice.city}, ${practice.state}`,
    ]
      .filter(Boolean)
      .join(" | ");
    if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(line).catch(() => {});
    } else if (typeof document !== "undefined") {
      const ta = document.createElement("textarea");
      ta.value = line;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      try {
        document.execCommand("copy");
      } catch {
        // Ignore unsupported clipboard
      }
      document.body.removeChild(ta);
    }
    setCopiedId(practice.id);
    setTimeout(() => setCopiedId(null), 1500);
  };

  return (
    <div className="space-y-3.5">
      {/* Header & Export Controls */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-zinc-900">
            Saved leads ({filtered.length})
          </h1>
          <p className="text-xs text-zinc-500 mt-0.5">
            Click any row for full evidence, notes, and profile links. Scroll right if columns
            overflow on narrow viewports.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={mergeLoading || practices.length < 2}
            onClick={() => void handleOpenDuplicatePreview()}
            className="inline-flex items-center space-x-1.5 rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50 whitespace-nowrap disabled:opacity-50"
          >
            <GitMerge className="h-3.5 w-3.5 text-zinc-500" />
            <span>{mergeLoading ? "Scanning..." : "Remove duplicates"}</span>
          </button>

          {onClearAll && practices.length > 0 && (
            <>
              <span className="hidden sm:inline-block h-5 w-px bg-zinc-200 mx-0.5" />
              <button
                type="button"
                onClick={() => {
                  if (window.confirm(`Clear all ${practices.length} saved lead(s)?`)) {
                    onClearAll();
                  }
                }}
                className="rounded-md border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-100 whitespace-nowrap"
              >
                Clear
              </button>
            </>
          )}

          <span className="hidden sm:inline-block h-5 w-px bg-zinc-200 mx-0.5" />

          <button
            type="button"
            onClick={() => setIsColumnModalOpen(true)}
            className="inline-flex items-center space-x-1.5 rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50"
          >
            <Sliders className="h-3.5 w-3.5 text-zinc-500" />
            <span>Columns</span>
          </button>

          <button
            type="button"
            onClick={() => {
              setWebhookResult(null);
              setIsWebhookOpen(true);
            }}
            disabled={filtered.length === 0}
            className="inline-flex items-center space-x-1.5 rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-50 whitespace-nowrap"
          >
            <Send className="h-3.5 w-3.5 text-zinc-500" />
            <span>Send to Webhook</span>
          </button>

          <button
            type="button"
            onClick={() => exportToCsv(filtered)}
            className="inline-flex items-center space-x-1.5 rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50"
          >
            <Download className="h-3.5 w-3.5 text-zinc-500" />
            <span>CSV</span>
          </button>

          <button
            type="button"
            onClick={() => downloadExcelReport(filtered)}
            className="inline-flex items-center space-x-1.5 rounded-md bg-zinc-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-zinc-800 whitespace-nowrap"
          >
            <Download className="h-3.5 w-3.5" />
            <span>Excel (.xlsx)</span>
          </button>
        </div>
      </div>

      {/* Saved Views / Presets Row */}
      {(presets.length > 0 || showSavePreset) && (
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="text-[11px] font-medium text-zinc-500">Saved views:</span>
          {presets.map((preset) => (
            <span
              key={preset.id}
              className="inline-flex items-center rounded-full border border-zinc-200 bg-white text-[11px] overflow-hidden"
            >
              <button
                type="button"
                onClick={() => applyPreset(preset)}
                className="px-2.5 py-0.5 font-medium text-zinc-700 hover:bg-zinc-50"
              >
                {preset.label}
              </button>
              <button
                type="button"
                aria-label={`Remove view ${preset.label}`}
                onClick={() => persistPresets(presets.filter((p) => p.id !== preset.id))}
                className="px-1.5 py-0.5 text-zinc-400 hover:text-rose-600 hover:bg-zinc-50 border-l border-zinc-100"
              >
                <X className="h-3 w-3" />
              </button>
            </span>
          ))}
          {showSavePreset && (
            <span className="inline-flex items-center gap-1">
              <input
                type="text"
                value={newPresetLabel}
                onChange={(e) => setNewPresetLabel(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") handleSavePreset();
                }}
                placeholder="e.g. Cardiology · Verified"
                className="w-44 rounded border border-zinc-300 bg-white px-2 py-0.5 text-[11px] text-zinc-900 focus:border-zinc-900 focus:outline-none"
              />
              <button
                type="button"
                onClick={handleSavePreset}
                className="rounded bg-zinc-900 px-2 py-0.5 text-[11px] font-medium text-white"
              >
                Save
              </button>
              <button
                type="button"
                onClick={() => setShowSavePreset(false)}
                className="text-zinc-400 hover:text-zinc-700"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </span>
          )}
        </div>
      )}

      {/* Filters (fixed flex-wrap so search input never collapses) */}
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-[240px] flex-1 basis-[260px]">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-400" />
          <input
            type="text"
            placeholder="Filter by facility, provider, phone, address, ZIP, or NPI..."
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            className="w-full rounded-md border border-zinc-200 bg-white py-1.5 pl-8 pr-3 text-xs text-zinc-900 placeholder-zinc-400 focus:border-zinc-900 focus:outline-none"
          />
        </div>

        <select
          value={selectedSpecialty}
          onChange={(e) => setSelectedSpecialty(e.target.value)}
          className="rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 focus:border-zinc-900 focus:outline-none shrink-0"
        >
          <option value="ALL">All specialties</option>
          {specialties
            .filter((s) => s !== "ALL")
            .map((spec) => (
              <option key={spec} value={spec}>
                {spec}
              </option>
            ))}
        </select>

        <select
          value={connectivityFilter}
          onChange={(e) => setConnectivityFilter(e.target.value as any)}
          className="rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 focus:border-zinc-900 focus:outline-none shrink-0"
        >
          <option value="ALL">All lines</option>
          <option value="DIRECT">Direct local only</option>
          <option value="NEW_SMALL">New / small + direct</option>
        </select>

        <select
          value={maxReviewsFilter}
          onChange={(e) => setMaxReviewsFilter(e.target.value)}
          aria-label="Filter by review count"
          className="rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 focus:border-zinc-900 focus:outline-none shrink-0"
        >
          <option value="ANY">Any reviews</option>
          <option value="NONE">0 / No reviews</option>
          <option value="10">&le; 10 reviews</option>
          <option value="20">&le; 20 reviews</option>
          <option value="50">&le; 50 reviews</option>
        </select>

        <select
          value={sortBy}
          onChange={(e) => setSortBy(e.target.value as any)}
          aria-label="Sort leads"
          className="rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 focus:border-zinc-900 focus:outline-none shrink-0"
        >
          <option value="score">Sort: Priority score</option>
          <option value="reviews_asc">Sort: Lowest reviews</option>
          <option value="newest_npi">Sort: Newest NPI date</option>
        </select>

        <select
          value={selectedOutreach}
          onChange={(e) => setSelectedOutreach(e.target.value)}
          className="rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 focus:border-zinc-900 focus:outline-none shrink-0"
        >
          <option value="ALL">All statuses</option>
          <option value="new">New</option>
          <option value="contacted">Contacted</option>
          <option value="qualified">Qualified</option>
          <option value="archived">Archived</option>
        </select>

        <label className="inline-flex items-center space-x-1.5 rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 cursor-pointer shrink-0">
          <input
            type="checkbox"
            checked={hasEmailOnly}
            onChange={(e) => setHasEmailOnly(e.target.checked)}
            className="rounded border-zinc-300 text-zinc-900 focus:ring-zinc-900"
          />
          <span>Has email</span>
        </label>

        <label className="inline-flex items-center space-x-1.5 rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 cursor-pointer shrink-0">
          <input
            type="checkbox"
            checked={hideChains}
            onChange={(e) => setHideChains(e.target.checked)}
            className="rounded border-zinc-300 text-zinc-900 focus:ring-zinc-900"
          />
          <span>Hide chains</span>
        </label>

        <button
          type="button"
          onClick={() => setShowSavePreset((v) => !v)}
          className="inline-flex items-center space-x-1 rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50 shrink-0"
          title="Save current filters as a reusable preset"
        >
          <BookmarkPlus className="h-3.5 w-3.5 text-zinc-500" />
          <span>Save view</span>
        </button>

        {hasActiveFilters && (
          <button
            type="button"
            onClick={() => {
              setSearchTerm("");
              setSelectedSpecialty("ALL");
              setConnectivityFilter("ALL");
              setMaxReviewsFilter("ANY");
              setSortBy("score");
              setSelectedOutreach("ALL");
              setHideChains(false);
              setHasEmailOnly(false);
            }}
            className="rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-600 hover:bg-zinc-50 hover:text-zinc-900 shrink-0"
          >
            Reset
          </button>
        )}
      </div>

      {/* Leads Table with compact widths & sticky right Status/Actions column */}
      <div className="overflow-hidden rounded-lg border border-zinc-200 bg-white">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-zinc-200 text-left text-xs">
            <thead className="bg-zinc-50 font-medium uppercase tracking-wider text-zinc-500 text-[10px]">
              <tr>
                <th className="px-2.5 py-2 min-w-[200px]">Facility &amp; Provider</th>
                <th className="px-2.5 py-2 min-w-[165px]">Phone &amp; Address</th>
                <th className="px-2.5 py-2 min-w-[130px]">Users &amp; Specialty</th>
                <th className="px-2.5 py-2 min-w-[120px]">Rating &amp; Links</th>
                <th className="px-2.5 py-2 w-[78px]">Match</th>
                <th className="sticky right-0 bg-zinc-50 px-2.5 py-2 w-[180px] border-l border-zinc-200 shadow-[-4px_0_8px_-4px_rgba(0,0,0,0.06)]">
                  Status &amp; Actions
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-100 bg-white">
              {filtered.length === 0 ? (
                <tr>
                  <td colSpan={6} className="py-12 text-center text-zinc-400">
                    No matching leads.
                  </td>
                </tr>
              ) : (
                filtered.map((practice) => {
                  const users = practice.users_count ?? practice.provider_count ?? 1;
                  const fullAddr =
                    practice.address ||
                    [practice.city, practice.state, practice.postal_code]
                      .filter(Boolean)
                      .join(", ");
                  const isClosed = practice.business_status === "CLOSED_PERMANENTLY";
                  const hasCrmMeta = Boolean(
                    practice.crm_notes ||
                      (practice.crm_tags && practice.crm_tags.length > 0) ||
                      practice.follow_up_date
                  );

                  return (
                    <tr
                      key={practice.id}
                      onClick={() => onSelectPractice(practice)}
                      className="group cursor-pointer transition-colors hover:bg-zinc-50/90"
                    >
                      <td className="px-2.5 py-2">
                        <div className="flex flex-wrap items-center gap-1">
                          <span className="font-medium text-zinc-900 leading-snug">
                            {practice.facility_name || practice.name}
                          </span>
                          {practice.is_newly_opened && (
                            <span
                              title={
                                practice.enumeration_date
                                  ? `NPI enumerated ${practice.enumeration_date}`
                                  : "Newly opened practice"
                              }
                              className="rounded bg-emerald-50 border border-emerald-200 px-1 py-0.5 text-[9px] font-medium text-emerald-700"
                            >
                              New
                            </span>
                          )}
                          {isClosed && (
                            <span className="rounded bg-red-50 border border-red-200 px-1 py-0.5 text-[9px] font-medium text-red-700">
                              Closed
                            </span>
                          )}
                        </div>
                        {practice.provider_name && (
                          <div className="text-[11px] text-zinc-600 mt-0.5">
                            {practice.provider_name}
                          </div>
                        )}
                        <div className="text-[10px] text-zinc-400 mt-0.5 flex flex-wrap items-center gap-1.5">
                          {practice.website_url ? (
                            <span className="truncate max-w-[180px]">
                              {practice.website_url.replace(/^https?:\/\/(www\.)?/, "")}
                            </span>
                          ) : (
                            <span className="rounded bg-zinc-100 px-1 text-[9px] text-zinc-500">
                              No site
                            </span>
                          )}
                          {practice.website_match_status === "low_confidence_review" && (
                            <span
                              title={
                                practice.website_match_reasons?.join(", ") ||
                                "Low-confidence domain match; manual review recommended"
                              }
                              className="rounded bg-amber-50 border border-amber-200 px-1 text-[9px] text-amber-800"
                            >
                              Review site
                            </span>
                          )}
                          {practice.primary_email && (
                            <span className="inline-flex items-center space-x-1">
                              <span className="truncate max-w-[175px]">
                                {practice.primary_email}
                              </span>
                              {practice.email_mx_valid === true && (
                                <span
                                  title="Verified MX record"
                                  className="rounded bg-emerald-50 px-1 text-[9px] font-medium text-emerald-700"
                                >
                                  MX
                                </span>
                              )}
                            </span>
                          )}
                        </div>
                        {hasCrmMeta && (
                          <div className="mt-1 flex flex-wrap items-center gap-1">
                            {(practice.crm_tags || []).map((tag) => (
                              <span
                                key={tag}
                                className={`rounded px-1.5 py-0.5 text-[9px] font-medium ${
                                  tag === "Do Not Contact"
                                    ? "bg-rose-50 text-rose-700 border border-rose-200"
                                    : tag === "Hot" || tag === "Warm"
                                      ? "bg-amber-50 text-amber-800 border border-amber-200"
                                      : "bg-zinc-100 text-zinc-600"
                                }`}
                              >
                                {tag}
                              </span>
                            ))}
                            {practice.follow_up_date && (
                              <span className="text-[9px] text-zinc-500 tabular-nums">
                                Follow-up: {practice.follow_up_date}
                              </span>
                            )}
                          </div>
                        )}
                      </td>

                      <td className="px-2.5 py-2">
                        <div className="flex items-center space-x-1 font-medium text-zinc-800 tabular-nums whitespace-nowrap">
                          <span>{practice.primary_phone || "—"}</span>
                          {(() => {
                            const phoneBadge = getPhoneBadgeMeta(practice.phone_type);
                            if (!phoneBadge) return null;
                            return (
                              <span
                                title={practice.phone_type_note || phoneBadge.label}
                                className={`rounded px-1 text-[9px] font-medium ${phoneBadge.toneClass}`}
                              >
                                {phoneBadge.label}
                              </span>
                            );
                          })()}
                        </div>
                        <div className="text-[10px] text-zinc-500 mt-0.5 leading-snug">
                          {fullAddr || "—"}
                        </div>
                      </td>

                      <td className="px-2.5 py-2">
                        <div className="text-zinc-800 tabular-nums">
                          {users} {users === 1 ? "user" : "users"} &middot;{" "}
                          <span className="text-zinc-600">{practice.specialty || "General"}</span>
                        </div>
                        <div className="mt-0.5 flex flex-wrap items-center gap-1 font-mono text-[10px] text-zinc-400">
                          <span>NPI {practice.npi || "—"}</span>
                          {practice.enumeration_date && (
                            <span className="font-sans text-zinc-500">
                              &middot; {practice.enumeration_date}
                            </span>
                          )}
                          {formatOwnershipLabel(practice.ownership_type) && (
                            <span className="font-sans text-zinc-500">
                              &middot; {formatOwnershipLabel(practice.ownership_type)}
                            </span>
                          )}
                        </div>
                      </td>

                      <td className="px-2.5 py-2">
                        <div className="text-zinc-800 tabular-nums text-[11px]">
                          {practice.google_rating !== null && practice.google_rating !== undefined
                            ? practice.google_reviews_count !== null &&
                              practice.google_reviews_count !== undefined
                              ? `${practice.google_rating} ★ (${practice.google_reviews_count})`
                              : `${practice.google_rating} ★`
                            : practice.google_reviews_count === 0
                              ? "0 reviews"
                              : "Unknown"}
                        </div>
                        <div className="flex flex-wrap gap-1.5 mt-0.5 text-[10px] text-zinc-500">
                          {safeExternalHref(practice.google_maps_url) && (
                            <a
                              href={safeExternalHref(practice.google_maps_url)}
                              target="_blank"
                              rel="noopener noreferrer"
                              onClick={(e) => e.stopPropagation()}
                              className="hover:text-zinc-900 underline decoration-zinc-300"
                            >
                              Maps
                            </a>
                          )}
                          {safeExternalHref(practice.clinical_directories?.yelp_url) && (
                            <a
                              href={safeExternalHref(practice.clinical_directories?.yelp_url)}
                              target="_blank"
                              rel="noopener noreferrer"
                              onClick={(e) => e.stopPropagation()}
                              className="hover:text-zinc-900 underline decoration-zinc-300"
                            >
                              Yelp
                            </a>
                          )}
                          {safeExternalHref(practice.social_profiles?.linkedin) && (
                            <a
                              href={safeExternalHref(practice.social_profiles?.linkedin)}
                              target="_blank"
                              rel="noopener noreferrer"
                              onClick={(e) => e.stopPropagation()}
                              className="hover:text-zinc-900 underline decoration-zinc-300"
                            >
                              LinkedIn
                            </a>
                          )}
                          {safeExternalHref(practice.clinical_directories?.doximity_url) && (
                            <a
                              href={safeExternalHref(practice.clinical_directories?.doximity_url)}
                              target="_blank"
                              rel="noopener noreferrer"
                              onClick={(e) => e.stopPropagation()}
                              className="hover:text-zinc-900 underline decoration-zinc-300"
                            >
                              Doximity
                            </a>
                          )}
                        </div>
                      </td>

                      <td className="px-2.5 py-2 tabular-nums">
                        {practice.verification_score !== null &&
                        practice.verification_score !== undefined ? (
                          <div>
                            <span className="text-emerald-700 font-medium text-[11px]">
                              V {Math.round(practice.verification_score)}
                            </span>
                            {practice.rcm_opportunity_score !== null &&
                              practice.rcm_opportunity_score !== undefined && (
                                <div className="text-[10px] text-zinc-500">
                                  RCM {Math.round(practice.rcm_opportunity_score)}
                                </div>
                              )}
                          </div>
                        ) : practice.ai_verification ? (
                          <span className="text-emerald-700 font-medium">
                            {practice.ai_verification.confidence}%
                          </span>
                        ) : (
                          <span className="text-zinc-400">—</span>
                        )}
                      </td>

                      <td
                        className="sticky right-0 bg-white group-hover:bg-zinc-50/90 px-2.5 py-2 border-l border-zinc-100 shadow-[-4px_0_8px_-4px_rgba(0,0,0,0.06)]"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <div className="flex items-center gap-1">
                          <select
                            value={practice.outreach_status || "new"}
                            onChange={(e) =>
                              onUpdateOutreachStatus(practice.id, e.target.value as any)
                            }
                            aria-label="Outreach status"
                            className="rounded border border-zinc-200 bg-white px-1.5 py-1 text-[11px] text-zinc-700 focus:border-zinc-900 focus:outline-none"
                          >
                            <option value="new">New</option>
                            <option value="contacted">Contacted</option>
                            <option value="qualified">Qualified</option>
                            <option value="archived">Archived</option>
                          </select>
                          {onUpdateLeadCrm && (
                            <button
                              type="button"
                              onClick={(e) => openCrmEditor(e, practice)}
                              title="Notes, tags & follow-up date"
                              className={`rounded p-1 hover:bg-zinc-100 ${
                                hasCrmMeta ? "text-zinc-900" : "text-zinc-400 hover:text-zinc-700"
                              }`}
                            >
                              <MessageSquare className="h-3.5 w-3.5" />
                            </button>
                          )}
                          {onEnrichLead && (
                            <button
                              type="button"
                              disabled={enrichingId === practice.id}
                              onClick={(e) => void handleRowEnrich(e, practice.id)}
                              title="Enrich: re-check email, MX, phone line, LinkedIn & office size"
                              className="rounded p-1 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-900 disabled:opacity-50"
                            >
                              <Sparkles
                                className={`h-3.5 w-3.5 ${
                                  enrichingId === practice.id ? "animate-pulse text-emerald-600" : ""
                                }`}
                              />
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={(e) => handleCopyContact(e, practice)}
                            title="Copy contact info"
                            className="rounded p-1 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700"
                          >
                            {copiedId === practice.id ? (
                              <Check className="h-3.5 w-3.5 text-emerald-600" />
                            ) : (
                              <Copy className="h-3.5 w-3.5" />
                            )}
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Side-by-Side Duplicate Merge Preview Modal */}
      {mergePairs && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-zinc-900/40 p-4">
          <div className="w-full max-w-3xl max-h-[85vh] rounded-lg border border-zinc-200 bg-white shadow-xl flex flex-col overflow-hidden">
            <div className="flex items-center justify-between border-b border-zinc-200 px-5 py-3.5">
              <div>
                <h2 className="text-sm font-semibold text-zinc-900">
                  Review &amp; Merge Duplicates ({mergePairs.length} pair
                  {mergePairs.length === 1 ? "" : "s"})
                </h2>
                <p className="text-[11px] text-zinc-500">
                  Choose which field values to keep from each record, or skip a pair to keep both.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setMergePairs(null)}
                className="rounded p-1 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="flex-1 overflow-y-auto p-5 space-y-4 text-xs">
              {mergePairs.map((pair) => {
                const isSkipped = skipPairIds.has(pair.pair_id);
                const picks = mergeChoices[pair.pair_id] || {};
                return (
                  <div
                    key={pair.pair_id}
                    className={`rounded-md border p-3 space-y-2 ${
                      isSkipped ? "border-zinc-200 bg-zinc-50 opacity-70" : "border-zinc-300 bg-white"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-medium text-zinc-900">
                        {pair.primary.facility_name || pair.primary.name}{" "}
                        <span className="text-[10px] font-normal text-zinc-500">
                          (matched: {pair.matched_signals.join(", ")})
                        </span>
                      </span>
                      <button
                        type="button"
                        onClick={() =>
                          setSkipPairIds((prev) => {
                            const next = new Set(prev);
                            if (next.has(pair.pair_id)) next.delete(pair.pair_id);
                            else next.add(pair.pair_id);
                            return next;
                          })
                        }
                        className="rounded border border-zinc-200 bg-white px-2 py-0.5 text-[11px] font-medium text-zinc-700 hover:bg-zinc-50"
                      >
                        {isSkipped ? "Include merge" : "Keep both"}
                      </button>
                    </div>
                    {!isSkipped && (
                      <div className="grid grid-cols-[110px_1fr_1fr] gap-1.5 text-[11px]">
                        <div className="text-zinc-400 font-medium">Field</div>
                        <div className="text-zinc-500 font-medium">Record A (Keep)</div>
                        <div className="text-zinc-500 font-medium">Record B (Duplicate)</div>
                        {MERGE_FIELDS.map((f) => {
                          const va = String(pair.primary[f.key] || "—");
                          const vb = String(pair.duplicate[f.key] || "—");
                          if (va === vb) return null;
                          const choice = picks[String(f.key)] || "a";
                          return (
                            <React.Fragment key={String(f.key)}>
                              <div className="text-zinc-600 py-1">{f.label}</div>
                              <button
                                type="button"
                                onClick={() =>
                                  setMergeChoices((prev) => ({
                                    ...prev,
                                    [pair.pair_id]: { ...prev[pair.pair_id], [String(f.key)]: "a" },
                                  }))
                                }
                                className={`text-left rounded border px-2 py-1 truncate ${
                                  choice === "a"
                                    ? "border-zinc-900 bg-zinc-900 text-white"
                                    : "border-zinc-200 bg-zinc-50 text-zinc-700 hover:bg-zinc-100"
                                }`}
                              >
                                {va}
                              </button>
                              <button
                                type="button"
                                onClick={() =>
                                  setMergeChoices((prev) => ({
                                    ...prev,
                                    [pair.pair_id]: { ...prev[pair.pair_id], [String(f.key)]: "b" },
                                  }))
                                }
                                className={`text-left rounded border px-2 py-1 truncate ${
                                  choice === "b"
                                    ? "border-zinc-900 bg-zinc-900 text-white"
                                    : "border-zinc-200 bg-zinc-50 text-zinc-700 hover:bg-zinc-100"
                                }`}
                              >
                                {vb}
                              </button>
                            </React.Fragment>
                          );
                        })}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
            <div className="flex items-center justify-end gap-2 border-t border-zinc-200 bg-zinc-50 px-5 py-3">
              <button
                type="button"
                onClick={() => setMergePairs(null)}
                className="rounded-md border border-zinc-200 bg-white px-3 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => void handleConfirmMerge()}
                className="rounded-md bg-zinc-900 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-zinc-800"
              >
                Apply merge
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Webhook Export Modal */}
      {isWebhookOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-zinc-900/40 p-4">
          <div className="w-full max-w-md rounded-lg border border-zinc-200 bg-white shadow-xl overflow-hidden">
            <div className="flex items-center justify-between border-b border-zinc-200 px-5 py-3">
              <h2 className="text-sm font-semibold text-zinc-900">
                Send {filtered.length} lead(s) to Webhook
              </h2>
              <button
                type="button"
                onClick={() => setIsWebhookOpen(false)}
                className="rounded p-1 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="p-5 space-y-3 text-xs">
              <p className="text-zinc-600">
                POSTs the currently filtered leads JSON to an HTTPS endpoint (e.g., n8n, Zapier,
                Make, or your CRM webhook). Private/internal IPs are blocked.
              </p>
              <input
                type="url"
                value={webhookUrl}
                onChange={(e) => setWebhookUrl(e.target.value)}
                placeholder="https://n8n.example.com/webhook/leadx-leads"
                className="w-full rounded-md border border-zinc-300 px-3 py-2 text-xs text-zinc-900 focus:border-zinc-900 focus:outline-none"
              />
              {webhookResult && (
                <div
                  className={`rounded border px-3 py-2 text-[11px] ${
                    webhookResult.ok
                      ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                      : "border-rose-200 bg-rose-50 text-rose-800"
                  }`}
                >
                  {webhookResult.message}
                </div>
              )}
            </div>
            <div className="flex items-center justify-end gap-2 border-t border-zinc-200 bg-zinc-50 px-5 py-3">
              <button
                type="button"
                onClick={() => setIsWebhookOpen(false)}
                className="rounded-md border border-zinc-200 bg-white px-3 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50"
              >
                Close
              </button>
              <button
                type="button"
                disabled={webhookBusy || !webhookUrl.trim()}
                onClick={() => void handleSendWebhook()}
                className="rounded-md bg-zinc-900 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-zinc-800 disabled:opacity-50"
              >
                {webhookBusy ? "Sending..." : "Send now"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Lightweight CRM Notes / Tags / Follow-up Modal */}
      {crmLead && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-zinc-900/40 p-4">
          <div className="w-full max-w-md rounded-lg border border-zinc-200 bg-white shadow-xl overflow-hidden">
            <div className="flex items-center justify-between border-b border-zinc-200 px-5 py-3">
              <div>
                <h2 className="text-sm font-semibold text-zinc-900">
                  {crmLead.facility_name || crmLead.name}
                </h2>
                <p className="text-[11px] text-zinc-500">Status, tags, notes &amp; follow-up</p>
              </div>
              <button
                type="button"
                onClick={() => setCrmLead(null)}
                className="rounded p-1 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="p-5 space-y-3 text-xs">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block font-medium text-zinc-700 mb-1">Status</label>
                  <select
                    value={crmStatus}
                    onChange={(e) => setCrmStatus(e.target.value as any)}
                    className="w-full rounded border border-zinc-300 bg-white px-2.5 py-1.5 text-xs"
                  >
                    <option value="new">New</option>
                    <option value="contacted">Contacted</option>
                    <option value="qualified">Qualified</option>
                    <option value="archived">Archived</option>
                  </select>
                </div>
                <div>
                  <label className="block font-medium text-zinc-700 mb-1">Follow-up date</label>
                  <input
                    type="date"
                    value={crmDate}
                    onChange={(e) => setCrmDate(e.target.value)}
                    className="w-full rounded border border-zinc-300 bg-white px-2.5 py-1.5 text-xs"
                  />
                </div>
              </div>
              <div>
                <label className="block font-medium text-zinc-700 mb-1">Tags</label>
                <div className="flex flex-wrap gap-1.5">
                  {QUICK_CRM_TAGS.map((tag) => {
                    const active = crmTags.includes(tag);
                    return (
                      <button
                        key={tag}
                        type="button"
                        onClick={() =>
                          setCrmTags((prev) =>
                            prev.includes(tag) ? prev.filter((t) => t !== tag) : [...prev, tag]
                          )
                        }
                        className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
                          active
                            ? "border-zinc-900 bg-zinc-900 text-white"
                            : "border-zinc-200 bg-zinc-50 text-zinc-700 hover:bg-zinc-100"
                        }`}
                      >
                        {tag}
                      </button>
                    );
                  })}
                </div>
              </div>
              <div>
                <label className="block font-medium text-zinc-700 mb-1">Notes</label>
                <textarea
                  rows={4}
                  value={crmNotes}
                  onChange={(e) => setCrmNotes(e.target.value)}
                  placeholder="Call notes, best contact window, decision maker name..."
                  className="w-full rounded border border-zinc-300 p-2 text-xs focus:border-zinc-900 focus:outline-none"
                />
              </div>
            </div>
            <div className="flex items-center justify-end gap-2 border-t border-zinc-200 bg-zinc-50 px-5 py-3">
              <button
                type="button"
                onClick={() => setCrmLead(null)}
                className="rounded-md border border-zinc-200 bg-white px-3 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={crmSaving}
                onClick={() => void handleSaveCrm()}
                className="rounded-md bg-zinc-900 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-zinc-800 disabled:opacity-50"
              >
                {crmSaving ? "Saving..." : "Save notes"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Column Selector Modal */}
      <ExportColumnModal
        isOpen={isColumnModalOpen}
        onClose={() => setIsColumnModalOpen(false)}
        practices={filtered}
      />
    </div>
  );
};
