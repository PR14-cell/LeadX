"use client";

import React from "react";
import { Building2, Award, Zap, Users } from "lucide-react";
import { Practice } from "../lib/api";

interface LeadStatsHeaderProps {
  practices: Practice[];
}

export const LeadStatsHeader: React.FC<LeadStatsHeaderProps> = ({ practices }) => {
  const total = practices.length;
  const tier1And2 = practices.filter(
    (p) => p.tier === "TIER_1_ENTERPRISE" || p.tier === "TIER_2_HIGH_VALUE" || (p.lead_score || 0) >= 70
  ).length;

  const avgScore =
    total > 0
      ? Math.round(practices.reduce((acc, curr) => acc + (curr.lead_score || 50), 0) / total)
      : 0;

  const totalProviders = practices.reduce((acc, curr) => acc + (curr.provider_count || 1), 0);
  const verifiedCount = practices.filter((p) => p.verification_status === "verified").length;

  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex items-center justify-between">
          <div>
            <p className="text-xs font-medium uppercase tracking-wider text-slate-500">
              Total Clinical Practices
            </p>
            <p className="mt-1 text-2xl font-bold tracking-tight text-slate-900">{total}</p>
          </div>
          <div className="flex h-11 w-11 items-center justify-center rounded-lg bg-blue-50 text-blue-600">
            <Building2 className="h-6 w-6" />
          </div>
        </div>
        <div className="mt-3 flex items-center text-xs text-slate-500">
          <span className="font-semibold text-emerald-600 mr-1.5">{verifiedCount} verified</span>
          <span>across all jurisdictions</span>
        </div>
      </div>

      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex items-center justify-between">
          <div>
            <p className="text-xs font-medium uppercase tracking-wider text-slate-500">
              Enterprise & High-Value
            </p>
            <p className="mt-1 text-2xl font-bold tracking-tight text-slate-900">{tier1And2}</p>
          </div>
          <div className="flex h-11 w-11 items-center justify-center rounded-lg bg-amber-50 text-amber-600">
            <Award className="h-6 w-6" />
          </div>
        </div>
        <div className="mt-3 flex items-center text-xs text-slate-500">
          <span className="font-semibold text-slate-700 mr-1.5">
            {total > 0 ? Math.round((tier1And2 / total) * 100) : 0}% of pipeline
          </span>
          <span>Tier 1 or Tier 2 qualified</span>
        </div>
      </div>

      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex items-center justify-between">
          <div>
            <p className="text-xs font-medium uppercase tracking-wider text-slate-500">
              Avg Lead Score
            </p>
            <p className="mt-1 text-2xl font-bold tracking-tight text-slate-900">
              {avgScore} <span className="text-sm font-normal text-slate-400">/ 100</span>
            </p>
          </div>
          <div className="flex h-11 w-11 items-center justify-center rounded-lg bg-emerald-50 text-emerald-600">
            <Zap className="h-6 w-6" />
          </div>
        </div>
        <div className="mt-3 flex items-center text-xs text-slate-500">
          <div className="w-full bg-slate-100 rounded-full h-1.5 overflow-hidden">
            <div
              className="bg-emerald-500 h-1.5 rounded-full transition-all duration-500"
              style={{ width: `${avgScore}%` }}
            />
          </div>
        </div>
      </div>

      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex items-center justify-between">
          <div>
            <p className="text-xs font-medium uppercase tracking-wider text-slate-500">
              Provider Network
            </p>
            <p className="mt-1 text-2xl font-bold tracking-tight text-slate-900">{totalProviders}</p>
          </div>
          <div className="flex h-11 w-11 items-center justify-center rounded-lg bg-purple-50 text-purple-600">
            <Users className="h-6 w-6" />
          </div>
        </div>
        <div className="mt-3 flex items-center text-xs text-slate-500">
          <span>Linked individual NPI-1 practitioners</span>
        </div>
      </div>
    </div>
  );
};

