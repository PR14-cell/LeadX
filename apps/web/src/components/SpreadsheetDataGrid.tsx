"use client";

import React, { useMemo, useState } from "react";
import { Search, Download, Sliders, Copy, Check } from "lucide-react";
import { Practice, exportToCsv, downloadExcelReport, safeExternalHref } from "../lib/api";
import { ExportColumnModal } from "./ExportColumnModal";
import { getPhoneBadgeMeta, formatOwnershipLabel } from "../lib/leadBadges";

interface SpreadsheetDataGridProps {
  practices: Practice[];
  onSelectPractice: (practice: Practice) => void;
  onUpdateOutreachStatus: (id: string, status: Practice["outreach_status"]) => void;
  onDeduplicate: () => void;
  onClearAll?: () => void;
}

const CLIENT_CHAIN_REGEX =
  /\b(concentra|gohealth|citymd|fastmed|afc|advocate|osf|minuteclinic|cvs|walgreens|optum|medexpress|nextcare|hca)\b|american family care|aspen dental|heartland dental|one medical|villagemd|carbon health|physicians immediate care|kaiser permanente|northwestern medicine/i;

export const SpreadsheetDataGrid: React.FC<SpreadsheetDataGridProps> = ({
  practices,
  onSelectPractice,
  onUpdateOutreachStatus,
  onDeduplicate,
  onClearAll,
}) => {
  const [searchTerm, setSearchTerm] = useState("");
  const [selectedSpecialty, setSelectedSpecialty] = useState("ALL");
  const [selectedOutreach, setSelectedOutreach] = useState("ALL");
  const [connectivityFilter, setConnectivityFilter] = useState<"ALL" | "DIRECT" | "NEW_SMALL">("ALL");
  const [maxReviewsFilter, setMaxReviewsFilter] = useState<string>("ANY");
  const [sortBy, setSortBy] = useState<"score" | "reviews_asc" | "newest_npi">("score");
  const [hideChains, setHideChains] = useState(false);
  const [isColumnModalOpen, setIsColumnModalOpen] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);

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

          return (
            matchSearch &&
            matchSpec &&
            matchOutreach &&
            matchConnectivity &&
            matchReviews &&
            matchChain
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
      sortBy,
    ]
  );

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
    <div className="space-y-4">
      {/* Header & Export Controls */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-zinc-900">
            Saved leads ({filtered.length})
          </h1>
          <p className="text-xs text-zinc-500 mt-0.5">
            Click any row for full practice details, verification notes, and CRM sync.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={onDeduplicate}
            className="rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50 whitespace-nowrap"
          >
            Remove duplicates
          </button>

          {onClearAll && practices.length > 0 && (
            <button
              onClick={() => {
                if (window.confirm(`Clear all ${practices.length} saved lead(s)?`)) {
                  onClearAll();
                }
              }}
              className="rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-600 hover:bg-zinc-50"
            >
              Clear
            </button>
          )}

          <button
            onClick={() => setIsColumnModalOpen(true)}
            className="inline-flex items-center space-x-1.5 rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50"
          >
            <Sliders className="h-3.5 w-3.5 text-zinc-500" />
            <span>Columns</span>
          </button>

          <button
            onClick={() => exportToCsv(filtered)}
            className="inline-flex items-center space-x-1.5 rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50"
          >
            <Download className="h-3.5 w-3.5 text-zinc-500" />
            <span>CSV</span>
          </button>

          <button
            onClick={() => downloadExcelReport(filtered)}
            className="inline-flex items-center space-x-1.5 rounded-md bg-zinc-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-zinc-800 whitespace-nowrap"
          >
            <Download className="h-3.5 w-3.5" />
            <span>Excel (.xlsx)</span>
          </button>
        </div>
      </div>

      {/* Filters */}
      <div className="flex flex-col sm:flex-row items-center gap-2.5">
        <div className="relative flex-1 w-full">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-400" />
          <input
            type="text"
            placeholder="Filter by facility, provider, phone, address, ZIP, or NPI..."
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            className="w-full rounded-md border border-zinc-200 bg-white py-1.5 pl-8 pr-3 text-xs text-zinc-900 placeholder-zinc-400 focus:border-zinc-900 focus:outline-none"
          />
        </div>

        <div className="flex flex-wrap items-center gap-2 w-full sm:w-auto">
          <select
            value={selectedSpecialty}
            onChange={(e) => setSelectedSpecialty(e.target.value)}
            className="rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 focus:border-zinc-900 focus:outline-none"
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
            className="rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 focus:border-zinc-900 focus:outline-none"
          >
            <option value="ALL">All lines</option>
            <option value="DIRECT">Direct local only</option>
            <option value="NEW_SMALL">New / small + direct</option>
          </select>

          <select
            value={maxReviewsFilter}
            onChange={(e) => setMaxReviewsFilter(e.target.value)}
            aria-label="Filter by review count"
            className="rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 focus:border-zinc-900 focus:outline-none"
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
            className="rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 focus:border-zinc-900 focus:outline-none"
          >
            <option value="score">Sort: Priority score</option>
            <option value="reviews_asc">Sort: Lowest reviews</option>
            <option value="newest_npi">Sort: Newest NPI date</option>
          </select>

          <select
            value={selectedOutreach}
            onChange={(e) => setSelectedOutreach(e.target.value)}
            className="rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 focus:border-zinc-900 focus:outline-none"
          >
            <option value="ALL">All statuses</option>
            <option value="new">New</option>
            <option value="contacted">Contacted</option>
            <option value="qualified">Qualified</option>
            <option value="archived">Archived</option>
          </select>

          <label className="inline-flex items-center space-x-1.5 rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 cursor-pointer">
            <input
              type="checkbox"
              checked={hideChains}
              onChange={(e) => setHideChains(e.target.checked)}
              className="rounded border-zinc-300 text-zinc-900 focus:ring-zinc-900"
            />
            <span>Hide chains</span>
          </label>

          {(searchTerm ||
            selectedSpecialty !== "ALL" ||
            connectivityFilter !== "ALL" ||
            maxReviewsFilter !== "ANY" ||
            sortBy !== "score" ||
            selectedOutreach !== "ALL" ||
            hideChains) && (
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
              }}
              className="rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-600 hover:bg-zinc-50 hover:text-zinc-900"
            >
              Reset
            </button>
          )}
        </div>
      </div>

      {/* Leads Table */}
      <div className="overflow-hidden rounded-lg border border-zinc-200 bg-white">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-zinc-200 text-left text-xs">
            <thead className="bg-zinc-50 font-medium uppercase tracking-wider text-zinc-500 text-[11px]">
              <tr>
                <th className="px-3.5 py-2.5">Facility &amp; Provider</th>
                <th className="px-3.5 py-2.5">Phone &amp; Address</th>
                <th className="px-3.5 py-2.5">Users &amp; Specialty</th>
                <th className="px-3.5 py-2.5">Rating &amp; Links</th>
                <th className="px-3.5 py-2.5">Match</th>
                <th className="px-3.5 py-2.5">Status</th>
                <th className="px-3.5 py-2.5 text-right"></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-100 bg-white">
              {filtered.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-12 text-center text-zinc-400">
                    No matching leads.
                  </td>
                </tr>
              ) : (
                filtered.map((practice) => {
                  const users = practice.users_count ?? practice.provider_count ?? 1;
                  const fullAddr =
                    practice.address ||
                    [practice.city, practice.state, practice.postal_code].filter(Boolean).join(", ");
                  const isClosed = practice.business_status === "CLOSED_PERMANENTLY";

                  return (
                    <tr
                      key={practice.id}
                      onClick={() => onSelectPractice(practice)}
                      className="cursor-pointer transition-colors hover:bg-zinc-50/90"
                    >
                      <td className="px-3.5 py-2.5">
                        <div className="flex items-center space-x-1.5">
                          <span className="font-medium text-zinc-900">
                            {practice.facility_name || practice.name}
                          </span>
                          {practice.is_newly_opened && (
                            <span
                              title={
                                practice.enumeration_date
                                  ? `NPI enumerated ${practice.enumeration_date}`
                                  : "Newly opened practice"
                              }
                              className="rounded bg-emerald-50 border border-emerald-200 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700"
                            >
                              New
                            </span>
                          )}
                          {isClosed && (
                            <span className="rounded bg-red-50 border border-red-200 px-1.5 py-0.5 text-[10px] font-medium text-red-700">
                              Closed
                            </span>
                          )}
                        </div>
                        {practice.provider_name && (
                          <div className="text-[11px] text-zinc-600 mt-0.5">
                            {practice.provider_name}
                          </div>
                        )}
                        <div className="text-[11px] text-zinc-400 mt-0.5 flex flex-wrap items-center gap-2">
                          {practice.website_url ? (
                            <span>{practice.website_url.replace(/^https?:\/\/(www\.)?/, "")}</span>
                          ) : (
                            <span className="rounded bg-zinc-100 px-1 text-[10px] text-zinc-500">
                              No site
                            </span>
                          )}
                          {practice.website_footprint === "minimal_booking" && (
                            <span className="rounded bg-amber-50 px-1 text-[10px] text-amber-700">
                              Minimal / booking
                            </span>
                          )}
                          {practice.primary_email && (
                            <span className="inline-flex items-center space-x-1">
                              <span>{practice.primary_email}</span>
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
                      </td>

                      <td className="px-3.5 py-2.5">
                        <div className="flex items-center space-x-1.5 font-medium text-zinc-800 tabular-nums whitespace-nowrap">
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
                        <div className="text-[11px] text-zinc-500 mt-0.5">
                          {fullAddr || "—"}
                        </div>
                      </td>

                      <td className="px-3.5 py-2.5">
                        <div className="text-zinc-800 tabular-nums">
                          {users} {users === 1 ? "user" : "users"} &middot;{" "}
                          <span className="text-zinc-600">{practice.specialty || "General"}</span>
                        </div>
                        <div className="mt-0.5 flex flex-wrap items-center gap-1.5 font-mono text-[10px] text-zinc-400">
                          <span>NPI {practice.npi || "—"}</span>
                          {practice.enumeration_date && (
                            <span className="font-sans text-zinc-500">
                              &middot; {practice.enumeration_date}
                            </span>
                          )}
                          {practice.domain_registered_date && (
                            <span className="font-sans text-zinc-500">
                              &middot; Domain {practice.domain_registered_date.slice(0, 4)}
                            </span>
                          )}
                          {(practice.address_provider_density ?? 1) > 1 && (
                            <span className="font-sans text-zinc-400">
                              &middot; {practice.address_provider_density} at addr
                            </span>
                          )}
                          {(practice.shared_director_count ?? 1) > 1 && (
                            <span className="font-sans text-amber-700">
                              &middot; Dir x{practice.shared_director_count}
                            </span>
                          )}
                          {practice.booking_cta_found && (
                            <span className="font-sans text-emerald-700">&middot; Booking CTA</span>
                          )}
                          {formatOwnershipLabel(practice.ownership_type) && (
                            <span className="font-sans text-zinc-500">
                              &middot; {formatOwnershipLabel(practice.ownership_type)}
                            </span>
                          )}
                        </div>
                      </td>

                      <td className="px-3.5 py-2.5">
                        <div className="text-zinc-800 tabular-nums">
                          {practice.google_rating !== null && practice.google_rating !== undefined
                            ? practice.google_reviews_count !== null &&
                              practice.google_reviews_count !== undefined
                              ? `${practice.google_rating} ★ (${practice.google_reviews_count})`
                              : `${practice.google_rating} ★ (reviews unknown)`
                            : practice.google_reviews_count === 0
                              ? "0 reviews (verified)"
                              : "Reviews unknown"}
                        </div>
                        <div className="flex flex-wrap gap-2 mt-0.5 text-[11px] text-zinc-500">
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
                          {safeExternalHref(practice.social_profiles?.facebook) && (
                            <a
                              href={safeExternalHref(practice.social_profiles?.facebook)}
                              target="_blank"
                              rel="noopener noreferrer"
                              onClick={(e) => e.stopPropagation()}
                              className="hover:text-zinc-900 underline decoration-zinc-300"
                            >
                              Facebook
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

                      <td className="px-3.5 py-2.5 tabular-nums">
                        {practice.verification_score !== null &&
                        practice.verification_score !== undefined ? (
                          <div>
                            <span className="text-emerald-700 font-medium">
                              Verif {Math.round(practice.verification_score)}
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

                      <td className="px-3.5 py-2.5" onClick={(e) => e.stopPropagation()}>
                        <select
                          value={practice.outreach_status || "new"}
                          onChange={(e) =>
                            onUpdateOutreachStatus(practice.id, e.target.value as any)
                          }
                          className="rounded border border-zinc-200 bg-white px-2 py-1 text-[11px] text-zinc-700 focus:border-zinc-900 focus:outline-none"
                        >
                          <option value="new">New</option>
                          <option value="contacted">Contacted</option>
                          <option value="qualified">Qualified</option>
                          <option value="archived">Archived</option>
                        </select>
                      </td>

                      <td className="px-3.5 py-2.5 text-right">
                        <button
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
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Column Selector Modal */}
      <ExportColumnModal
        isOpen={isColumnModalOpen}
        onClose={() => setIsColumnModalOpen(false)}
        practices={filtered}
      />
    </div>
  );
};
