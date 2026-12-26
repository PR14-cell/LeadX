"use client";

import React, { useEffect, useRef, useState } from "react";
import { X, ExternalLink, RefreshCw, Send, Check, Globe } from "lucide-react";
import {
  Practice,
  PracticeEnrichment,
  RuntimeApiOverrides,
  DeepInspectResult,
  LeadEvidenceTimeline,
  LeadFeedbackType,
  fetchPracticeEnrichment,
  fetchLeadEvidenceTimeline,
  submitLeadFeedback,
  calculatePracticeScore,
  syncLeadToCRM,
  crossReferenceLead,
  deepInspectLeadSite,
  AICrossReferenceResult,
  safeExternalHref,
} from "../lib/api";
import { getPhoneBadgeMeta, formatOwnershipLabel } from "../lib/leadBadges";

const FEEDBACK_BUTTON_GROUPS: Array<{
  group: string;
  items: Array<{ type: LeadFeedbackType; label: string; tone?: "good" | "bad" | "neutral" }>;
}> = [
  {
    group: "Identity & Affiliation",
    items: [
      { type: "correct_practice", label: "Correct practice", tone: "good" },
      { type: "wrong_practice", label: "Wrong practice", tone: "bad" },
      { type: "correct_provider_affiliation", label: "Right provider link", tone: "good" },
      { type: "incorrect_provider_affiliation", label: "Wrong provider link", tone: "bad" },
      { type: "decision_maker_identified", label: "Decision maker found", tone: "good" },
    ],
  },
  {
    group: "Phone & Ownership",
    items: [
      { type: "direct_office_line_confirmed", label: "Direct line confirmed", tone: "good" },
      { type: "correct_phone", label: "Correct phone", tone: "good" },
      { type: "shared_reception", label: "Shared reception", tone: "neutral" },
      { type: "disconnected_phone", label: "Disconnected phone", tone: "bad" },
      { type: "independent_practice", label: "Independent clinic", tone: "good" },
      { type: "corporate_owned_practice", label: "Corporate chain", tone: "bad" },
    ],
  },
  {
    group: "Outreach Outcomes",
    items: [
      { type: "follow_up_required", label: "Follow-up", tone: "neutral" },
      { type: "interested", label: "Interested", tone: "neutral" },
      { type: "not_interested", label: "Not interested", tone: "bad" },
      { type: "converted_customer", label: "Converted customer", tone: "good" },
    ],
  },
];

interface LeadDetailPanelProps {
  practice: Practice | null;
  onClose: () => void;
  onScoreUpdated: (updatedPractice: Practice) => void;
  apiOverrides?: RuntimeApiOverrides;
}

export const LeadDetailPanel: React.FC<LeadDetailPanelProps> = ({
  practice,
  onClose,
  onScoreUpdated,
  apiOverrides,
}) => {
  const [enrichment, setEnrichment] = useState<PracticeEnrichment | null>(null);
  const [isScoring, setIsScoring] = useState(false);
  const [isSyncingCrm, setIsSyncingCrm] = useState(false);
  const [crmSuccessMsg, setCrmSuccessMsg] = useState<string | null>(null);
  const [crmDestination, setCrmDestination] = useState<"hubspot" | "salesforce" | "webhook">(
    "hubspot"
  );
  const [isCrossReferencing, setIsCrossReferencing] = useState(false);
  const [crossRefResult, setCrossRefResult] = useState<AICrossReferenceResult | null>(null);
  const [isInspectingSite, setIsInspectingSite] = useState(false);
  const [inspectResult, setInspectResult] = useState<DeepInspectResult | null>(null);
  const [timeline, setTimeline] = useState<LeadEvidenceTimeline | null>(null);
  const [feedbackNote, setFeedbackNote] = useState("");
  const [feedbackBusy, setFeedbackBusy] = useState<string | null>(null);
  const [feedbackBanner, setFeedbackBanner] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const activePracticeIdRef = useRef<string | null>(null);
  activePracticeIdRef.current = practice?.id ?? null;

  useEffect(() => {
    if (!practice) {
      setEnrichment(null);
      setCrossRefResult(null);
      setInspectResult(null);
      setCrmSuccessMsg(null);
      setTimeline(null);
      setFeedbackBanner(null);
      setFeedbackNote("");
      setActionError(null);
      return;
    }
    setEnrichment(null);
    setCrossRefResult(null);
    setInspectResult(null);
    setCrmSuccessMsg(null);
    setFeedbackBanner(null);
    setFeedbackNote("");
    setActionError(null);
    let isMounted = true;

    fetchPracticeEnrichment(practice.id, practice)
      .then((data) => {
        if (isMounted) setEnrichment(data);
      })
      .catch(() => {
        if (isMounted) setEnrichment(null);
      });

    fetchLeadEvidenceTimeline(practice)
      .then((tl) => {
        if (!isMounted) return;
        setTimeline(tl);
        if (
          tl?.practice_id &&
          tl.practice_id !== practice.id &&
          /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(tl.practice_id)
        ) {
          fetchPracticeEnrichment(tl.practice_id, practice)
            .then((enriched) => {
              if (isMounted) setEnrichment(enriched);
            })
            .catch(() => {});
        }
      })
      .catch(() => {
        if (isMounted) setTimeline(null);
      });

    return () => {
      isMounted = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [practice?.id]);

  if (!practice) return null;

  const handleSubmitFeedback = async (feedbackType: LeadFeedbackType) => {
    const targetPractice = practice;
    setFeedbackBusy(feedbackType);
    setFeedbackBanner(null);
    try {
      const uuidRe = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
      await submitLeadFeedback({
        practice_id: uuidRe.test(targetPractice.id) ? targetPractice.id : undefined,
        practice_name: targetPractice.facility_name || targetPractice.name,
        npi: targetPractice.npi,
        website_url: targetPractice.website_url,
        phone: targetPractice.primary_phone,
        feedback_type: feedbackType,
        notes: feedbackNote.trim() || undefined,
      });
      if (activePracticeIdRef.current !== targetPractice.id) return;
      setFeedbackNote("");
      setFeedbackBanner(`Recorded feedback: ${feedbackType.replace(/_/g, " ")}`);
      const nextTl = await fetchLeadEvidenceTimeline(targetPractice).catch(() => null);
      if (nextTl && activePracticeIdRef.current === targetPractice.id) {
        setTimeline(nextTl);
      }
    } catch (err) {
      if (activePracticeIdRef.current === targetPractice.id) {
        setFeedbackBanner(err instanceof Error ? err.message : "Failed to save feedback");
      }
    } finally {
      setFeedbackBusy(null);
    }
  };

  const handleRecalculateScore = async () => {
    const targetPractice = practice;
    const uuidRe = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
    const resolvedId = uuidRe.test(targetPractice.id)
      ? targetPractice.id
      : timeline?.practice_id || targetPractice.id;
    setIsScoring(true);
    setActionError(null);
    try {
      const breakdown = await calculatePracticeScore(resolvedId);
      if (activePracticeIdRef.current === targetPractice.id && enrichment) {
        setEnrichment({
          ...enrichment,
          score: breakdown.total_score,
          tier: breakdown.tier,
          scale_score: breakdown.scale_score,
          tech_score: breakdown.tech_score,
          reachability_score: breakdown.reachability_score,
          verification_score: breakdown.verification_score,
          rationale: breakdown.rationale,
        });
      }
      onScoreUpdated({
        ...targetPractice,
        lead_score: breakdown.total_score,
        verification_score: breakdown.verification_score,
        rcm_opportunity_score: breakdown.rcm_opportunity_score,
        ownership_type: breakdown.ownership_type ?? targetPractice.ownership_type,
        service_recommendations:
          breakdown.service_recommendations ?? targetPractice.service_recommendations,
        tier: breakdown.tier,
      });
    } catch (err) {
      if (activePracticeIdRef.current === targetPractice.id) {
        setActionError(err instanceof Error ? err.message : "Failed to update score.");
      }
    } finally {
      setIsScoring(false);
    }
  };

  const handleSyncCrm = async () => {
    const targetPractice = practice;
    const uuidRe = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
    const resolvedId = uuidRe.test(targetPractice.id)
      ? targetPractice.id
      : timeline?.practice_id || targetPractice.id;
    setIsSyncingCrm(true);
    setCrmSuccessMsg(null);
    setActionError(null);
    try {
      const res = await syncLeadToCRM({
        practice_id: resolvedId,
        destination: crmDestination,
        deal_name: `${targetPractice.name}`,
        deal_notes: enrichment?.sales_brief?.pitch || "Verified clinic lead.",
      });
      if (activePracticeIdRef.current === targetPractice.id) {
        setCrmSuccessMsg(`Synced to ${crmDestination} (${res.crm_record_id})`);
      }
    } catch (err) {
      if (activePracticeIdRef.current === targetPractice.id) {
        setActionError(err instanceof Error ? err.message : "CRM sync failed.");
      }
    } finally {
      setIsSyncingCrm(false);
    }
  };

  const handleCrossReference = async () => {
    const targetPractice = practice;
    setIsCrossReferencing(true);
    try {
      const addressParts = [targetPractice.city, targetPractice.state].filter(Boolean);
      const techList = [
        ...(targetPractice.detected_technologies?.ehr || []),
        ...(targetPractice.detected_technologies?.patient_portal || []),
        ...(targetPractice.detected_technologies?.online_scheduling || []),
      ];
      const websiteSample = [
        targetPractice.name,
        targetPractice.specialty ? `Specialty: ${targetPractice.specialty}.` : "",
        techList.length > 0 ? `Detected technologies: ${techList.join(", ")}.` : "",
        enrichment?.website_intelligence?.ehr_system
          ? `EHR: ${enrichment.website_intelligence.ehr_system}.`
          : "",
      ]
        .filter(Boolean)
        .join(" ");

      const res = await crossReferenceLead({
        npi: targetPractice.npi || undefined,
        practice_name: targetPractice.name,
        city: targetPractice.city || undefined,
        state: targetPractice.state || undefined,
        phone: targetPractice.primary_phone || undefined,
        website_url: targetPractice.website_url || undefined,
        website_text_sample: websiteSample || undefined,
        npi_official_name: targetPractice.legal_name || targetPractice.name,
        npi_official_address: addressParts.length > 0 ? addressParts.join(", ") : undefined,
        npi_taxonomy: targetPractice.specialty || undefined,
        api_overrides: apiOverrides,
      });
      if (activePracticeIdRef.current === targetPractice.id) {
        setCrossRefResult(res);
      }
    } catch (err) {
      if (activePracticeIdRef.current === targetPractice.id) {
        setActionError(err instanceof Error ? err.message : "Verification check failed.");
      }
    } finally {
      setIsCrossReferencing(false);
    }
  };

  const handleDeepInspect = async () => {
    const targetPractice = practice;
    if (!targetPractice?.website_url) return;
    setIsInspectingSite(true);
    try {
      const res = await deepInspectLeadSite(targetPractice.website_url);
      if (activePracticeIdRef.current === targetPractice.id) {
        setInspectResult(res);
      }
      onScoreUpdated({
        ...targetPractice,
        primary_email: res.email || targetPractice.primary_email,
        emails: res.emails.length > 0 ? res.emails : targetPractice.emails,
        email_mx_valid:
          res.email_mx_valid !== undefined ? res.email_mx_valid : targetPractice.email_mx_valid,
        site_status: res.site_status,
        page_title: res.page_title || targetPractice.page_title,
        booking_cta_found: res.booking_cta_found || targetPractice.booking_cta_found,
        users_count: Math.max(
          targetPractice.users_count ?? 1,
          res.estimated_providers_onsite || 1
        ),
      });
    } catch (err) {
      if (activePracticeIdRef.current === targetPractice.id) {
        setActionError(err instanceof Error ? err.message : "Site inspection request failed.");
      }
    } finally {
      setIsInspectingSite(false);
    }
  };

  const score = enrichment?.score ?? practice.lead_score ?? null;
  const users = practice.users_count ?? enrichment?.provider_count ?? practice.provider_count ?? 1;
  const fullAddr =
    practice.address ||
    [practice.city, practice.state, practice.postal_code].filter(Boolean).join(", ");

  return (
    <div className="fixed inset-0 z-50 overflow-hidden bg-zinc-900/30">
      <div className="absolute inset-y-0 right-0 flex max-w-full pl-10">
        <div className="w-screen max-w-lg h-full border-l border-zinc-200 bg-white shadow-xl flex flex-col overflow-hidden">
          {/* Header */}
          <div className="border-b border-zinc-200 px-6 py-4 flex items-start justify-between">
            <div>
              <h2 className="text-base font-semibold text-zinc-900">
                {practice.facility_name || practice.name}
              </h2>
              {practice.provider_name && (
                <p className="text-xs text-zinc-600 mt-0.5">{practice.provider_name}</p>
              )}
              <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs text-zinc-500">
                <span className="font-mono">NPI {practice.npi || "—"}</span>
                <span>{practice.specialty || "General"}</span>
                <span>{users} {users === 1 ? "user" : "users"}</span>
              </div>
            </div>
            <button
              onClick={onClose}
              aria-label="Close details"
              className="rounded p-1 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700"
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          {/* Body */}
          <div className="flex-1 overflow-y-auto p-6 space-y-5 text-xs">
            {actionError && (
              <div className="rounded-md border border-rose-200 bg-rose-50 px-3 py-2 flex items-center justify-between gap-2 text-rose-800">
                <span>{actionError}</span>
                <button
                  type="button"
                  onClick={() => setActionError(null)}
                  className="text-rose-600 hover:text-rose-900"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            )}
            {/* Contact & Address */}
            <div className="rounded-lg border border-zinc-200 p-4 space-y-2">
              <div className="font-medium text-zinc-900">Contact &amp; location</div>
              <div className="grid grid-cols-3 gap-2 text-xs">
                <span className="text-zinc-500">Phone</span>
                <span className="col-span-2 text-zinc-900 tabular-nums flex flex-wrap items-center gap-1.5">
                  <span>{practice.primary_phone || "—"}</span>
                  {(() => {
                    const badge = getPhoneBadgeMeta(practice.phone_type);
                    if (!badge) return null;
                    return (
                      <span
                        title={practice.phone_type_note || badge.label}
                        className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${badge.toneClass}`}
                      >
                        {badge.label}
                        {typeof practice.phone_confidence === "number"
                          ? ` (${Math.round(practice.phone_confidence * 100)}%)`
                          : ""}
                      </span>
                    );
                  })()}
                </span>

                {formatOwnershipLabel(practice.ownership_type) && (
                  <>
                    <span className="text-zinc-500">Ownership</span>
                    <span className="col-span-2 text-zinc-900">
                      {formatOwnershipLabel(practice.ownership_type)}
                      {practice.ownership_note ? ` — ${practice.ownership_note}` : ""}
                    </span>
                  </>
                )}

                {(practice.confirmed_opening_date ||
                  practice.organization_npi_enumeration_date ||
                  practice.provider_npi_enumeration_date ||
                  practice.estimated_opening_period ||
                  practice.enumeration_date) && (
                  <>
                    <span className="text-zinc-500">Practice recency</span>
                    <span className="col-span-2 text-zinc-900 space-y-0.5 tabular-nums">
                      {practice.confirmed_opening_date && (
                        <div>Confirmed open: {practice.confirmed_opening_date}</div>
                      )}
                      {practice.organization_npi_enumeration_date && (
                        <div>Org NPI-2: {practice.organization_npi_enumeration_date}</div>
                      )}
                      {practice.provider_npi_enumeration_date && (
                        <div>Provider NPI-1: {practice.provider_npi_enumeration_date}</div>
                      )}
                      {practice.estimated_opening_period && (
                        <div className="text-zinc-600">
                          Est. period: {practice.estimated_opening_period}
                        </div>
                      )}
                      {!practice.confirmed_opening_date &&
                        !practice.organization_npi_enumeration_date &&
                        !practice.provider_npi_enumeration_date &&
                        practice.enumeration_date && (
                          <div>
                            NPI {practice.enumeration_date}
                            {practice.is_newly_opened ? " (Newly opened signal)" : ""}
                          </div>
                        )}
                    </span>
                  </>
                )}

                {practice.domain_registered_date && (
                  <>
                    <span className="text-zinc-500">Domain age</span>
                    <span className="col-span-2 text-zinc-900 tabular-nums">
                      {practice.domain_registered_date}
                      {typeof practice.domain_age_days === "number"
                        ? ` (${practice.domain_age_days} days)`
                        : ""}
                    </span>
                  </>
                )}

                {practice.priority_reasons && practice.priority_reasons.length > 0 && (
                  <>
                    <span className="text-zinc-500">Priority signals</span>
                    <span className="col-span-2 text-zinc-700">
                      {practice.priority_reasons.join(" · ")}
                    </span>
                  </>
                )}

                <span className="text-zinc-500">Email</span>
                <span className="col-span-2 text-zinc-900 break-all">
                  {practice.primary_email || "—"}
                </span>

                <span className="text-zinc-500">Address</span>
                <span className="col-span-2 text-zinc-900">{fullAddr || "—"}</span>

                <span className="text-zinc-500">Website</span>
                <span className="col-span-2">
                  {safeExternalHref(practice.website_url) ? (
                    <a
                      href={safeExternalHref(practice.website_url)}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-zinc-900 underline decoration-zinc-300 inline-flex items-center space-x-1"
                    >
                      <span>{practice.website_url!.replace(/^https?:\/\/(www\.)?/, "")}</span>
                      <ExternalLink className="h-3 w-3 text-zinc-400" />
                    </a>
                  ) : (
                    "—"
                  )}
                </span>

                {practice.website_url && (
                  <>
                    <span className="text-zinc-500">Web footprint</span>
                    <span className="col-span-2 text-zinc-700">
                      {practice.website_footprint === "minimal_booking"
                        ? "Minimal / booking-only link"
                        : practice.website_footprint === "full_site"
                          ? "Dedicated website"
                          : "No live website"}
                      {typeof practice.website_match_score === "number" && (
                        <span className="ml-1.5 text-zinc-500 tabular-nums">
                          (match {practice.website_match_score}
                          {practice.website_match_status === "low_confidence_review"
                            ? " · review"
                            : ""}
                          )
                        </span>
                      )}
                    </span>
                  </>
                )}

                <span className="text-zinc-500">Address density</span>
                <span className="col-span-2 text-zinc-700 tabular-nums">
                  {practice.address_provider_density ?? 1}{" "}
                  {(practice.address_provider_density ?? 1) === 1
                    ? "provider at this street address"
                    : "providers at this street address"}
                  {(practice.shared_director_count ?? 1) > 1
                    ? ` · Director across ${practice.shared_director_count} clinics`
                    : ""}
                  {practice.chain_matched ? ` · Chain: ${practice.chain_matched}` : ""}
                </span>

                {(practice.site_status && practice.site_status !== "no_site") && (
                  <>
                    <span className="text-zinc-500">Site pre-check</span>
                    <span className="col-span-2 text-zinc-700">
                      {practice.site_status}
                      {practice.booking_cta_found ? " · Booking/contact CTA found" : ""}
                      {practice.page_title ? ` · "${practice.page_title}"` : ""}
                    </span>
                  </>
                )}

                <span className="text-zinc-500">Google rating</span>
                <span className="col-span-2 text-zinc-900 tabular-nums">
                  {practice.google_rating !== null && practice.google_rating !== undefined
                    ? practice.google_reviews_count !== null &&
                      practice.google_reviews_count !== undefined
                      ? `${practice.google_rating} ★ (${practice.google_reviews_count} reviews)`
                      : `${practice.google_rating} ★ (reviews unknown)`
                    : practice.google_reviews_count === 0
                      ? "0 reviews (verified)"
                      : "Reviews unknown"}
                </span>
              </div>

              {/* External Profile Links */}
              <div className="pt-2 border-t border-zinc-100 flex flex-wrap items-center justify-between gap-2 text-[11px] font-medium text-zinc-600">
                <div className="flex flex-wrap gap-3">
                  {safeExternalHref(practice.google_maps_url) && (
                    <a
                      href={safeExternalHref(practice.google_maps_url)}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="hover:text-zinc-900 underline decoration-zinc-300"
                    >
                      Google Maps
                    </a>
                  )}
                  {safeExternalHref(practice.clinical_directories?.yelp_url) && (
                    <a
                      href={safeExternalHref(practice.clinical_directories?.yelp_url)}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="hover:text-zinc-900 underline decoration-zinc-300"
                    >
                      Yelp
                    </a>
                  )}
                  {safeExternalHref(practice.clinical_directories?.doximity_url) && (
                    <a
                      href={safeExternalHref(practice.clinical_directories?.doximity_url)}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="hover:text-zinc-900 underline decoration-zinc-300"
                    >
                      Doximity
                    </a>
                  )}
                  {safeExternalHref(practice.clinical_directories?.healthgrades_url) && (
                    <a
                      href={safeExternalHref(practice.clinical_directories?.healthgrades_url)}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="hover:text-zinc-900 underline decoration-zinc-300"
                    >
                      Healthgrades
                    </a>
                  )}
                  {safeExternalHref(practice.social_profiles?.linkedin) && (
                    <a
                      href={safeExternalHref(practice.social_profiles?.linkedin)}
                      target="_blank"
                      rel="noopener noreferrer"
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
                      className="hover:text-zinc-900 underline decoration-zinc-300"
                    >
                      Facebook
                    </a>
                  )}
                  {safeExternalHref(practice.social_profiles?.instagram) && (
                    <a
                      href={safeExternalHref(practice.social_profiles?.instagram)}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="hover:text-zinc-900 underline decoration-zinc-300"
                    >
                      Instagram
                    </a>
                  )}
                </div>

                {practice.website_url && (
                  <button
                    type="button"
                    onClick={handleDeepInspect}
                    disabled={isInspectingSite}
                    className="inline-flex items-center space-x-1 rounded border border-zinc-200 bg-white px-2 py-1 text-[11px] font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-50"
                  >
                    <Globe className={`h-3 w-3 ${isInspectingSite ? "animate-pulse" : ""}`} />
                    <span>{isInspectingSite ? "Inspecting..." : "Inspect live site"}</span>
                  </button>
                )}
              </div>

              {inspectResult && (
                <div className="rounded border border-zinc-200 bg-zinc-50 p-2.5 text-[11px] space-y-1 text-zinc-700">
                  <div className="flex items-center justify-between font-medium text-zinc-900">
                    <span>Site inspection ({inspectResult.mode})</span>
                    <span
                      className={
                        inspectResult.reachable ? "text-emerald-700" : "text-amber-700"
                      }
                    >
                      {inspectResult.site_status}
                    </span>
                  </div>
                  {inspectResult.page_title && <div>Title: {inspectResult.page_title}</div>}
                  {inspectResult.email && <div>Email found: {inspectResult.email}</div>}
                  <div className="text-zinc-500">{inspectResult.note}</div>
                </div>
              )}
            </div>

            {/* Verification Check */}
            <div className="rounded-lg border border-zinc-200 p-4 space-y-3">
              <div className="flex items-center justify-between">
                <span className="font-medium text-zinc-900">Record verification</span>
                <button
                  onClick={handleCrossReference}
                  disabled={isCrossReferencing}
                  className="inline-flex items-center space-x-1 rounded-md border border-zinc-200 bg-white px-2.5 py-1 text-[11px] font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-50"
                >
                  <RefreshCw className={`h-3 w-3 ${isCrossReferencing ? "animate-spin" : ""}`} />
                  <span>{isCrossReferencing ? "Checking..." : "Re-check"}</span>
                </button>
              </div>

              {crossRefResult ? (
                <div className="space-y-2">
                  <div className="flex items-center justify-between text-[11px]">
                    <span className="text-zinc-500">Confidence</span>
                    <span className="font-semibold text-zinc-900 tabular-nums">
                      {crossRefResult.verification_confidence}% ({crossRefResult.match_status})
                    </span>
                  </div>
                  <p className="text-zinc-600 leading-relaxed">{crossRefResult.ai_reasoning}</p>
                  <div className="text-[11px] text-zinc-400">
                    Method: {crossRefResult.llm_model_used}
                  </div>
                  {crossRefResult.discrepancies.length > 0 && (
                    <div className="rounded border border-amber-200 bg-amber-50 p-2.5 text-amber-900 space-y-1 text-[11px]">
                      {crossRefResult.discrepancies.map((d, i) => (
                        <div key={i}>
                          <strong>{d.field}:</strong> {d.explanation}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ) : practice.ai_verification ? (
                <div className="space-y-1">
                  <div className="text-zinc-900 font-medium tabular-nums">
                    {practice.ai_verification.confidence}% match
                  </div>
                  <p className="text-zinc-600">{practice.ai_verification.reasoning}</p>
                </div>
              ) : (
                <p className="text-zinc-500">Run verification to compare Maps and NPPES fields.</p>
              )}
            </div>

            {/* Software & Score */}
            <div className="rounded-lg border border-zinc-200 p-4 space-y-3">
              <div className="flex items-center justify-between">
                <span className="font-medium text-zinc-900">
                  Lead score ({score != null ? `${score}/100` : "Unscored"})
                  {practice.scoring_version && (
                    <span className="ml-1.5 text-[10px] font-mono text-zinc-400">
                      {practice.scoring_version}
                    </span>
                  )}
                </span>
                <button
                  onClick={handleRecalculateScore}
                  disabled={isScoring}
                  className="text-[11px] font-medium text-zinc-600 hover:text-zinc-900 underline decoration-zinc-300"
                >
                  {isScoring ? "Updating..." : "Recalculate"}
                </button>
              </div>

              {/* 5-Axis Explainable Confidence & Commercial Breakdown */}
              {(practice.identity_confidence != null ||
                practice.business_existence_confidence != null ||
                practice.contact_accuracy_confidence != null ||
                practice.practice_independence_confidence != null) && (
                <div className="space-y-1.5 rounded border border-zinc-100 bg-zinc-50/70 p-2.5 text-[11px]">
                  {(
                    [
                      ["Identity confidence", practice.identity_confidence],
                      ["Business existence", practice.business_existence_confidence],
                      ["Contact accuracy", practice.contact_accuracy_confidence],
                      ["Practice independence", practice.practice_independence_confidence],
                      ["RCM opportunity", practice.rcm_opportunity_score],
                    ] as Array<[string, number | null | undefined]>
                  )
                    .filter(([, val]) => val != null)
                    .map(([label, val]) => (
                      <div key={label} className="space-y-0.5">
                        <div className="flex justify-between text-zinc-600">
                          <span>{label}</span>
                          <span className="font-semibold text-zinc-900 tabular-nums">
                            {Math.round(val || 0)}/100
                          </span>
                        </div>
                        <div className="h-1.5 w-full rounded bg-zinc-200 overflow-hidden">
                          <div
                            className="h-full bg-zinc-800 rounded"
                            style={{ width: `${Math.min(100, Math.max(0, val || 0))}%` }}
                          />
                        </div>
                      </div>
                    ))}
                </div>
              )}

              {practice.score_explanations &&
                Object.keys(practice.score_explanations).length > 0 && (
                  <div className="space-y-1 text-[11px] text-zinc-600">
                    {Object.entries(practice.score_explanations).map(([axis, reasons]) =>
                      reasons && reasons.length > 0 ? (
                        <div key={axis}>
                          <span className="font-medium capitalize text-zinc-800">
                            {axis.replace(/_/g, " ")}:
                          </span>{" "}
                          {reasons.join(" · ")}
                        </div>
                      ) : null
                    )}
                  </div>
                )}

              {/* Observed RCM & Public Activity Signals */}
              {(practice.rcm_signals?.billing_coding_hiring ||
                practice.rcm_signals?.front_desk_hiring ||
                practice.rcm_signals?.prior_auth_mentions ||
                (practice.rcm_signals?.accepted_insurances?.length || 0) > 0 ||
                (practice.activity_signals?.length || 0) > 0) && (
                <div className="pt-2 border-t border-zinc-100 space-y-1.5">
                  <div className="text-[11px] font-medium text-zinc-700">
                    Observed Commercial &amp; Activity Evidence
                  </div>
                  <div className="flex flex-wrap gap-1.5 text-[10px]">
                    {practice.rcm_signals?.billing_coding_hiring && (
                      <span className="rounded border border-blue-200 bg-blue-50 px-2 py-0.5 text-blue-800">
                        Billing / coding hiring
                      </span>
                    )}
                    {practice.rcm_signals?.front_desk_hiring && (
                      <span className="rounded border border-blue-200 bg-blue-50 px-2 py-0.5 text-blue-800">
                        Front-desk hiring
                      </span>
                    )}
                    {practice.rcm_signals?.prior_auth_mentions && (
                      <span className="rounded border border-amber-200 bg-amber-50 px-2 py-0.5 text-amber-800">
                        Prior-auth complexity
                      </span>
                    )}
                    {(practice.rcm_signals?.accepted_insurances || []).slice(0, 5).map((ins) => (
                      <span
                        key={ins}
                        className="rounded border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-zinc-700"
                      >
                        {ins}
                      </span>
                    ))}
                    {(practice.activity_signals || []).map((act) => (
                      <span
                        key={act}
                        className="rounded border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-emerald-800"
                      >
                        {act}
                      </span>
                    ))}
                  </div>
                </div>
              )}

              <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-[11px] text-zinc-600">
                <div className="flex justify-between">
                  <span>Scale</span>
                  <span className="font-medium text-zinc-900 tabular-nums">
                    {enrichment ? `${enrichment.scale_score} / 30` : "—"}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span>Technology</span>
                  <span className="font-medium text-zinc-900 tabular-nums">
                    {enrichment ? `${enrichment.tech_score} / 25` : "—"}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span>Reachability</span>
                  <span className="font-medium text-zinc-900 tabular-nums">
                    {enrichment ? `${enrichment.reachability_score} / 25` : "—"}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span>Verification score</span>
                  <span className="font-medium text-zinc-900 tabular-nums">
                    {(enrichment?.verification_score ?? practice.verification_score) != null
                      ? `${Math.round((enrichment?.verification_score ?? practice.verification_score)!)} / 100`
                      : "—"}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span>RCM opportunity</span>
                  <span className="font-medium text-zinc-900 tabular-nums">
                    {(enrichment?.rcm_opportunity_score ?? practice.rcm_opportunity_score) != null
                      ? `${Math.round((enrichment?.rcm_opportunity_score ?? practice.rcm_opportunity_score)!)} / 100`
                      : "—"}
                  </span>
                </div>
              </div>

              {(enrichment?.service_recommendations?.length ||
                practice.service_recommendations?.length) ? (
                <div className="pt-2 border-t border-zinc-100">
                  <div className="text-[11px] text-zinc-500 mb-1">Recommended services</div>
                  <div className="flex flex-wrap gap-1.5">
                    {(enrichment?.service_recommendations || practice.service_recommendations || []).map(
                      (rec, idx) => (
                        <span
                          key={idx}
                          className="rounded border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] text-emerald-800"
                        >
                          {rec}
                        </span>
                      )
                    )}
                  </div>
                </div>
              ) : null}

              {practice.data_quality_issues && practice.data_quality_issues.length > 0 && (
                <div className="pt-2 border-t border-zinc-100">
                  <div className="text-[11px] text-amber-700 font-medium mb-1">
                    Data quality alerts
                  </div>
                  <div className="space-y-1">
                    {practice.data_quality_issues.map((issue, idx) => (
                      <div
                        key={idx}
                        className="rounded border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] text-amber-900"
                      >
                        <strong>{issue.field_name || issue.field || issue.issue_type}:</strong>{" "}
                        {typeof issue.details === "object" && issue.details !== null
                          ? JSON.stringify(issue.details)
                          : issue.details || issue.issue_type}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div className="pt-2 border-t border-zinc-100">
                <div className="text-[11px] text-zinc-500 mb-1">Detected tools</div>
                {(() => {
                  const tools = Object.values(
                    enrichment?.detected_technologies || practice.detected_technologies || {}
                  )
                    .flat()
                    .filter(Boolean);
                  if (tools.length === 0) {
                    return <div className="text-[11px] text-zinc-400">None detected</div>;
                  }
                  return (
                    <div className="flex flex-wrap gap-1.5">
                      {tools.map((tech, idx) => (
                        <span
                          key={idx}
                          className="rounded border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[11px] text-zinc-700"
                        >
                          {tech}
                        </span>
                      ))}
                    </div>
                  );
                })()}
              </div>
            </div>

            {/* Field Evidence & Verification Timeline */}
            {timeline &&
              (timeline.field_evidence.length > 0 ||
                timeline.verification_history.length > 0) && (
                <div className="rounded-lg border border-zinc-200 p-4 space-y-2.5">
                  <div className="font-medium text-zinc-900">
                    Field Evidence &amp; Verification Timeline
                  </div>
                  <div className="space-y-1.5 max-h-48 overflow-y-auto text-[11px]">
                    {timeline.field_evidence.map((ev) => (
                      <div
                        key={ev.id}
                        className="rounded border border-zinc-100 bg-zinc-50 px-2.5 py-1.5 space-y-0.5"
                      >
                        <div className="flex items-center justify-between">
                          <span className="font-medium text-zinc-900">{ev.field_name}</span>
                          <span
                            className={`rounded px-1.5 py-0.5 text-[10px] ${
                              ev.evidence_status === "verified"
                                ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                                : ev.evidence_status === "conflicting" ||
                                    ev.evidence_status === "outdated"
                                  ? "bg-amber-50 text-amber-800 border border-amber-200"
                                  : "bg-zinc-100 text-zinc-600"
                            }`}
                          >
                            {ev.evidence_status}
                          </span>
                        </div>
                        <div className="text-zinc-700 break-words">
                          {typeof ev.observed_value === "object"
                            ? JSON.stringify(ev.observed_value)
                            : String(ev.observed_value)}
                        </div>
                        <div className="text-[10px] text-zinc-400">
                          {ev.source || "Discovery"} &middot; First seen{" "}
                          {ev.first_observed_at?.slice(0, 10) || "—"}
                        </div>
                        {ev.conflicting_values && ev.conflicting_values.length > 0 && (
                          <div className="text-[10px] text-amber-700">
                            Prior conflict: {JSON.stringify(ev.conflicting_values[0]?.value)}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}

            {/* Team Verification & Outreach Feedback (15 outcome signals) */}
            <div className="rounded-lg border border-zinc-200 p-4 space-y-3">
              <div className="font-medium text-zinc-900">
                Verification &amp; Outreach Feedback
              </div>
              <input
                type="text"
                value={feedbackNote}
                onChange={(e) => setFeedbackNote(e.target.value)}
                placeholder="Optional note (decision-maker name, phone verification, call outcome)..."
                className="w-full rounded-md border border-zinc-300 bg-white px-2.5 py-1.5 text-[11px] text-zinc-800 placeholder:text-zinc-400 focus:border-zinc-900 focus:outline-none"
              />
              {feedbackBanner && (
                <div className="rounded border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-[11px] text-emerald-800">
                  {feedbackBanner}
                </div>
              )}
              <div className="space-y-2">
                {FEEDBACK_BUTTON_GROUPS.map((grp) => (
                  <div key={grp.group} className="space-y-1">
                    <div className="text-[10px] font-medium uppercase tracking-wide text-zinc-400">
                      {grp.group}
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {grp.items.map((btn) => (
                        <button
                          key={btn.type}
                          type="button"
                          disabled={feedbackBusy !== null}
                          onClick={() => handleSubmitFeedback(btn.type)}
                          className={`rounded border px-2 py-1 text-[10px] font-medium transition-colors disabled:opacity-50 ${
                            btn.tone === "good"
                              ? "border-emerald-200 bg-emerald-50/70 text-emerald-800 hover:bg-emerald-100"
                              : btn.tone === "bad"
                                ? "border-rose-200 bg-rose-50/70 text-rose-800 hover:bg-rose-100"
                                : "border-zinc-200 bg-white text-zinc-700 hover:bg-zinc-50"
                          }`}
                        >
                          {feedbackBusy === btn.type ? "Saving..." : btn.label}
                        </button>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {/* Push to CRM */}
            <div className="rounded-lg border border-zinc-200 p-4 space-y-2.5">
              <div className="font-medium text-zinc-900">Send to CRM</div>
              {crmSuccessMsg ? (
                <div className="flex items-center space-x-1.5 text-emerald-700 font-medium">
                  <Check className="h-3.5 w-3.5" />
                  <span>{crmSuccessMsg}</span>
                </div>
              ) : (
                <div className="flex items-center space-x-2">
                  <select
                    value={crmDestination}
                    onChange={(e) => setCrmDestination(e.target.value as any)}
                    className="flex-1 rounded-md border border-zinc-300 bg-white px-2.5 py-1.5 text-xs text-zinc-800 focus:border-zinc-900 focus:outline-none"
                  >
                    <option value="hubspot">HubSpot</option>
                    <option value="salesforce">Salesforce</option>
                    <option value="webhook">Webhook</option>
                  </select>
                  <button
                    onClick={handleSyncCrm}
                    disabled={isSyncingCrm}
                    className="inline-flex items-center space-x-1.5 rounded-md bg-zinc-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-zinc-800 disabled:opacity-50"
                  >
                    <Send className="h-3 w-3" />
                    <span>{isSyncingCrm ? "Sending..." : "Send"}</span>
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
