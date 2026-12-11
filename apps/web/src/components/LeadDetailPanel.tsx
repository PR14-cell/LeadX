"use client";

import React, { useEffect, useState } from "react";
import { X, ExternalLink, RefreshCw, Send, Check, Globe } from "lucide-react";
import {
  Practice,
  PracticeEnrichment,
  RuntimeApiOverrides,
  DeepInspectResult,
  fetchPracticeEnrichment,
  calculatePracticeScore,
  syncLeadToCRM,
  crossReferenceLead,
  deepInspectLeadSite,
  AICrossReferenceResult,
  safeExternalHref,
} from "../lib/api";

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

  useEffect(() => {
    if (!practice) {
      setEnrichment(null);
      setCrossRefResult(null);
      setInspectResult(null);
      setCrmSuccessMsg(null);
      return;
    }
    setCrossRefResult(null);
    setInspectResult(null);
    setCrmSuccessMsg(null);
    let isMounted = true;

    fetchPracticeEnrichment(practice.id, practice).then((data) => {
      if (isMounted) setEnrichment(data);
    });

    return () => {
      isMounted = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [practice?.id]);

  if (!practice) return null;

  const handleRecalculateScore = async () => {
    setIsScoring(true);
    try {
      const breakdown = await calculatePracticeScore(practice.id);
      if (enrichment) {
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
        ...practice,
        lead_score: breakdown.total_score,
        tier: breakdown.tier,
      });
    } catch {
      alert("Failed to update score.");
    } finally {
      setIsScoring(false);
    }
  };

  const handleSyncCrm = async () => {
    setIsSyncingCrm(true);
    setCrmSuccessMsg(null);
    try {
      const res = await syncLeadToCRM({
        practice_id: practice.id,
        destination: crmDestination,
        deal_name: `${practice.name}`,
        deal_notes: enrichment?.sales_brief?.pitch || "Verified clinic lead.",
      });
      setCrmSuccessMsg(`Synced to ${crmDestination} (${res.crm_record_id})`);
    } catch {
      alert("CRM sync failed.");
    } finally {
      setIsSyncingCrm(false);
    }
  };

  const handleCrossReference = async () => {
    setIsCrossReferencing(true);
    try {
      const addressParts = [practice.city, practice.state].filter(Boolean);
      const techList = [
        ...(practice.detected_technologies?.ehr || []),
        ...(practice.detected_technologies?.patient_portal || []),
        ...(practice.detected_technologies?.online_scheduling || []),
      ];
      const websiteSample = [
        practice.name,
        practice.specialty ? `Specialty: ${practice.specialty}.` : "",
        techList.length > 0 ? `Detected technologies: ${techList.join(", ")}.` : "",
        enrichment?.website_intelligence?.ehr_system
          ? `EHR: ${enrichment.website_intelligence.ehr_system}.`
          : "",
      ]
        .filter(Boolean)
        .join(" ");

      const res = await crossReferenceLead({
        npi: practice.npi || undefined,
        practice_name: practice.name,
        city: practice.city || undefined,
        state: practice.state || undefined,
        phone: practice.primary_phone || undefined,
        website_url: practice.website_url || undefined,
        website_text_sample: websiteSample || undefined,
        npi_official_name: practice.legal_name || practice.name,
        npi_official_address: addressParts.length > 0 ? addressParts.join(", ") : undefined,
        npi_taxonomy: practice.specialty || undefined,
        api_overrides: apiOverrides,
      });
      setCrossRefResult(res);
    } catch {
      alert("Verification check failed.");
    } finally {
      setIsCrossReferencing(false);
    }
  };

  const handleDeepInspect = async () => {
    if (!practice?.website_url) return;
    setIsInspectingSite(true);
    try {
      const res = await deepInspectLeadSite(practice.website_url);
      setInspectResult(res);
      onScoreUpdated({
        ...practice,
        primary_email: res.email || practice.primary_email,
        emails: res.emails.length > 0 ? res.emails : practice.emails,
        email_mx_valid:
          res.email_mx_valid !== undefined ? res.email_mx_valid : practice.email_mx_valid,
        site_status: res.site_status,
        page_title: res.page_title || practice.page_title,
        booking_cta_found: res.booking_cta_found || practice.booking_cta_found,
        users_count: Math.max(practice.users_count ?? 1, res.estimated_providers_onsite || 1),
      });
    } catch {
      alert("Site inspection request failed.");
    } finally {
      setIsInspectingSite(false);
    }
  };

  const score = enrichment?.score ?? practice.lead_score ?? 75;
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
            {/* Contact & Address */}
            <div className="rounded-lg border border-zinc-200 p-4 space-y-2">
              <div className="font-medium text-zinc-900">Contact &amp; location</div>
              <div className="grid grid-cols-3 gap-2 text-xs">
                <span className="text-zinc-500">Phone</span>
                <span className="col-span-2 text-zinc-900 tabular-nums flex flex-wrap items-center gap-1.5">
                  <span>{practice.primary_phone || "—"}</span>
                  {practice.phone_type === "direct_local" && (
                    <span className="rounded bg-emerald-50 border border-emerald-200 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700">
                      Direct line
                    </span>
                  )}
                  {(practice.phone_type === "toll_free" || practice.phone_type === "likely_ivr") && (
                    <span className="rounded bg-amber-50 border border-amber-200 px-1.5 py-0.5 text-[10px] font-medium text-amber-700">
                      Likely IVR / Toll-free
                    </span>
                  )}
                </span>

                {practice.enumeration_date && (
                  <>
                    <span className="text-zinc-500">NPI opened</span>
                    <span className="col-span-2 text-zinc-900 tabular-nums">
                      {practice.enumeration_date}
                      {practice.is_newly_opened ? " (Newly opened)" : ""}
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
                  {practice.google_rating
                    ? `${practice.google_rating} ★ (${practice.google_reviews_count ?? 0} reviews)`
                    : practice.google_reviews_count === 0
                      ? "0 reviews (early clinic signal)"
                      : "No rating yet (early clinic signal)"}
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
                <span className="font-medium text-zinc-900">Lead score ({score}/100)</span>
                <button
                  onClick={handleRecalculateScore}
                  disabled={isScoring}
                  className="text-[11px] font-medium text-zinc-600 hover:text-zinc-900 underline decoration-zinc-300"
                >
                  {isScoring ? "Updating..." : "Recalculate"}
                </button>
              </div>

              <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-[11px] text-zinc-600">
                <div className="flex justify-between">
                  <span>Scale</span>
                  <span className="font-medium text-zinc-900 tabular-nums">
                    {enrichment?.scale_score ?? 20} / 30
                  </span>
                </div>
                <div className="flex justify-between">
                  <span>Technology</span>
                  <span className="font-medium text-zinc-900 tabular-nums">
                    {enrichment?.tech_score ?? 15} / 25
                  </span>
                </div>
                <div className="flex justify-between">
                  <span>Reachability</span>
                  <span className="font-medium text-zinc-900 tabular-nums">
                    {enrichment?.reachability_score ?? 20} / 25
                  </span>
                </div>
                <div className="flex justify-between">
                  <span>Verification</span>
                  <span className="font-medium text-zinc-900 tabular-nums">
                    {enrichment?.verification_score ?? 15} / 20
                  </span>
                </div>
              </div>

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
