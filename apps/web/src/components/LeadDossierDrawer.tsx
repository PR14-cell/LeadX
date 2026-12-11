"use client";

import React, { useEffect, useState } from "react";
import {
  X,
  ExternalLink,
  Sparkles,
  ShieldCheck,
  Building2,
  Users,
  MapPin,
  Server,
  Zap,
  Target,
  CheckCircle2,
  Phone,
  Mail,
  RefreshCw,
} from "lucide-react";
import { Practice, PracticeEnrichment, fetchPracticeEnrichment, calculatePracticeScore, safeExternalHref } from "../lib/api";

interface LeadDossierDrawerProps {
  practice: Practice | null;
  onClose: () => void;
  onScoreUpdated: (updatedPractice: Practice) => void;
}

export const LeadDossierDrawer: React.FC<LeadDossierDrawerProps> = ({
  practice,
  onClose,
  onScoreUpdated,
}) => {
  const [enrichment, setEnrichment] = useState<PracticeEnrichment | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [isScoring, setIsScoring] = useState(false);

  useEffect(() => {
    if (!practice) {
      setEnrichment(null);
      return;
    }
    let isMounted = true;
    setIsLoading(true);

    fetchPracticeEnrichment(practice.id)
      .then((data) => {
        if (isMounted) setEnrichment(data);
      })
      .finally(() => {
        if (isMounted) setIsLoading(false);
      });

    return () => {
      isMounted = false;
    };
  }, [practice]);

  if (!practice) return null;

  const handleRecalculateScore = async () => {
    if (!practice) return;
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
      alert("Failed to recalculate score.");
    } finally {
      setIsScoring(false);
    }
  };

  const score = enrichment?.score ?? practice.lead_score ?? 75;
  const tier = enrichment?.tier ?? practice.tier ?? "TIER_2_HIGH_VALUE";

  return (
    <div className="fixed inset-0 z-50 overflow-hidden bg-slate-900/40 backdrop-blur-sm">
      <div className="absolute inset-y-0 right-0 flex max-w-full pl-10">
        <div className="w-screen max-w-xl bg-white shadow-2xl flex flex-col">
          {/* Header */}
          <div className="border-b border-slate-200 bg-slate-50/70 px-6 py-5">
            <div className="flex items-start justify-between">
              <div>
                <div className="flex items-center space-x-2">
                  <span className="inline-flex items-center rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-semibold text-emerald-700 ring-1 ring-inset ring-emerald-600/20">
                    <ShieldCheck className="h-3.5 w-3.5 mr-1" />
                    {practice.verification_status.toUpperCase()}
                  </span>
                  <span className="text-xs text-slate-400 font-mono">ID: {practice.id.slice(0, 8)}</span>
                </div>
                <h2 className="mt-2 text-xl font-bold text-slate-900">{practice.name}</h2>
                {practice.legal_name && practice.legal_name !== practice.name && (
                  <p className="text-xs text-slate-500">{practice.legal_name}</p>
                )}
              </div>
              <button
                onClick={onClose}
                className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-200 hover:text-slate-600"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            {/* Contact row */}
            <div className="mt-4 flex flex-wrap gap-4 text-xs text-slate-600">
              {safeExternalHref(practice.website_url) && (
                <a
                  href={safeExternalHref(practice.website_url)}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center space-x-1 text-blue-600 hover:underline"
                >
                  <span>{practice.website_url!.replace(/^https?:\/\/(www\.)?/, "")}</span>
                  <ExternalLink className="h-3 w-3" />
                </a>
              )}
              {practice.primary_phone && (
                <span className="inline-flex items-center space-x-1">
                  <Phone className="h-3.5 w-3.5 text-slate-400" />
                  <span>{practice.primary_phone}</span>
                </span>
              )}
              {practice.primary_email && (
                <span className="inline-flex items-center space-x-1">
                  <Mail className="h-3.5 w-3.5 text-slate-400" />
                  <span>{practice.primary_email}</span>
                </span>
              )}
            </div>
          </div>

          {/* Body */}
          <div className="flex-1 overflow-y-auto p-6 space-y-6">
            {/* Score Card */}
            <div className="rounded-xl border border-blue-100 bg-gradient-to-br from-blue-50/50 to-indigo-50/30 p-5">
              <div className="flex items-center justify-between">
                <div>
                  <span className="text-xs font-bold uppercase tracking-wider text-blue-600">
                    Lead Qualification Score
                  </span>
                  <div className="mt-1 flex items-baseline space-x-2">
                    <span className="text-3xl font-extrabold text-slate-900">{score}</span>
                    <span className="text-sm font-medium text-slate-400">/ 100</span>
                  </div>
                </div>

                <div className="text-right">
                  <span className="inline-flex items-center rounded-lg bg-blue-600 px-3 py-1 text-xs font-bold text-white shadow-sm">
                    {tier.replace(/_/g, " ")}
                  </span>
                  <div className="mt-2">
                    <button
                      onClick={handleRecalculateScore}
                      disabled={isScoring}
                      className="inline-flex items-center space-x-1 text-xs font-semibold text-blue-600 hover:text-blue-800 disabled:opacity-50"
                    >
                      <RefreshCw className={`h-3 w-3 ${isScoring ? "animate-spin" : ""}`} />
                      <span>{isScoring ? "Recalculating..." : "Recalculate"}</span>
                    </button>
                  </div>
                </div>
              </div>

              {/* 4 Pillars Breakdown */}
              <div className="mt-5 space-y-3 border-t border-blue-100/80 pt-4 text-xs">
                <div>
                  <div className="flex justify-between font-semibold text-slate-700 mb-1">
                    <span>Clinical Scale (Size &amp; Roster)</span>
                    <span>{enrichment?.scale_score ?? 24} / 30</span>
                  </div>
                  <div className="h-1.5 w-full bg-blue-100 rounded-full overflow-hidden">
                    <div
                      className="h-1.5 bg-blue-600 rounded-full"
                      style={{ width: `${((enrichment?.scale_score ?? 24) / 30) * 100}%` }}
                    />
                  </div>
                </div>

                <div>
                  <div className="flex justify-between font-semibold text-slate-700 mb-1">
                    <span>Technology Adoption (EHR &amp; Portal)</span>
                    <span>{enrichment?.tech_score ?? 22} / 25</span>
                  </div>
                  <div className="h-1.5 w-full bg-blue-100 rounded-full overflow-hidden">
                    <div
                      className="h-1.5 bg-indigo-600 rounded-full"
                      style={{ width: `${((enrichment?.tech_score ?? 22) / 25) * 100}%` }}
                    />
                  </div>
                </div>

                <div>
                  <div className="flex justify-between font-semibold text-slate-700 mb-1">
                    <span>Reachability &amp; Key Contacts</span>
                    <span>{enrichment?.reachability_score ?? 20} / 25</span>
                  </div>
                  <div className="h-1.5 w-full bg-blue-100 rounded-full overflow-hidden">
                    <div
                      className="h-1.5 bg-emerald-600 rounded-full"
                      style={{ width: `${((enrichment?.reachability_score ?? 20) / 25) * 100}%` }}
                    />
                  </div>
                </div>

                <div>
                  <div className="flex justify-between font-semibold text-slate-700 mb-1">
                    <span>Registry Verification</span>
                    <span>{enrichment?.verification_score ?? 18} / 20</span>
                  </div>
                  <div className="h-1.5 w-full bg-blue-100 rounded-full overflow-hidden">
                    <div
                      className="h-1.5 bg-teal-600 rounded-full"
                      style={{ width: `${((enrichment?.verification_score ?? 18) / 20) * 100}%` }}
                    />
                  </div>
                </div>
              </div>
            </div>

            {/* AI Sales Angle & Outreach Brief */}
            {enrichment?.sales_brief && (
              <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                <div className="flex items-center space-x-2 text-slate-900 font-bold text-sm">
                  <Sparkles className="h-4 w-4 text-amber-500" />
                  <span>AI Strategic Sales Angle</span>
                  <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-bold text-amber-800">
                    {enrichment.sales_brief.urgency} PRIORITY
                  </span>
                </div>
                <div className="mt-3 space-y-2 text-xs">
                  <div>
                    <span className="font-semibold text-slate-700">Recommended Angle: </span>
                    <span className="text-slate-600 font-medium">{enrichment.sales_brief.angle}</span>
                  </div>
                  <div>
                    <span className="font-semibold text-slate-700">Target Persona: </span>
                    <span className="text-slate-600">{enrichment.sales_brief.target_persona}</span>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-3 text-slate-700 italic border border-slate-100 mt-2">
                    &ldquo;{enrichment.sales_brief.pitch}&rdquo;
                  </div>
                </div>
              </div>
            )}

            {/* Technology Stack Detected */}
            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="flex items-center space-x-2 text-slate-900 font-bold text-sm">
                <Server className="h-4 w-4 text-blue-600" />
                <span>Detected Healthcare Systems</span>
              </div>
              <div className="mt-3 space-y-2 text-xs">
                {Object.entries(enrichment?.detected_technologies || practice.detected_technologies || {}).map(
                  ([category, techs]) => (
                    <div key={category} className="flex items-start justify-between py-1 border-b border-slate-100">
                      <span className="font-semibold uppercase tracking-wider text-slate-500">
                        {category.replace(/_/g, " ")}:
                      </span>
                      <div className="flex flex-wrap gap-1 justify-end">
                        {(techs as string[]).map((t, idx) => (
                          <span
                            key={idx}
                            className="inline-flex items-center rounded bg-slate-100 px-2 py-0.5 font-medium text-slate-800"
                          >
                            {t}
                          </span>
                        ))}
                      </div>
                    </div>
                  )
                )}
              </div>
            </div>

            {/* Clinical Footprint */}
            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="flex items-center space-x-2 text-slate-900 font-bold text-sm">
                <Building2 className="h-4 w-4 text-slate-600" />
                <span>Roster &amp; Locations Overview</span>
              </div>
              <div className="mt-3 grid grid-cols-3 gap-3 text-center">
                <div className="rounded-lg bg-slate-50 p-3">
                  <div className="text-lg font-bold text-slate-900">
                    {enrichment?.provider_count ?? practice.provider_count ?? 1}
                  </div>
                  <div className="text-xs text-slate-500">Active Providers</div>
                </div>
                <div className="rounded-lg bg-slate-50 p-3">
                  <div className="text-lg font-bold text-slate-900">
                    {enrichment?.location_count ?? practice.location_count ?? 1}
                  </div>
                  <div className="text-xs text-slate-500">Clinical Sites</div>
                </div>
                <div className="rounded-lg bg-slate-50 p-3">
                  <div className="text-lg font-bold text-slate-900">
                    {enrichment?.employee_count ?? practice.employee_count ?? 0}
                  </div>
                  <div className="text-xs text-slate-500">Tracked Staff</div>
                </div>
              </div>
            </div>

            {/* Qualification Rationale */}
            {enrichment?.rationale && enrichment.rationale.length > 0 && (
              <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                <div className="flex items-center space-x-2 text-slate-900 font-bold text-sm">
                  <Target className="h-4 w-4 text-emerald-600" />
                  <span>Qualification Rationale</span>
                </div>
                <ul className="mt-3 space-y-1.5 text-xs text-slate-600">
                  {enrichment.rationale.map((r, i) => (
                    <li key={i} className="flex items-start space-x-2">
                      <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500 mt-0.5 shrink-0" />
                      <span>{r}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

