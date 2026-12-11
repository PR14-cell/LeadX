"use client";

import React, { useState } from "react";
import {
  ExternalLink,
  Search,
  Filter,
  CheckCircle2,
  Clock,
  AlertCircle,
  Sparkles,
  ChevronRight,
  Server,
  Layers,
  Phone,
  Mail,
} from "lucide-react";
import { Practice, safeExternalHref } from "../lib/api";

interface LeadsTableProps {
  practices: Practice[];
  onSelectPractice: (practice: Practice) => void;
  onScorePractice: (practice: Practice) => void;
  isLoading: boolean;
  onRefresh: () => void;
}

export const LeadsTable: React.FC<LeadsTableProps> = ({
  practices,
  onSelectPractice,
  onScorePractice,
  isLoading,
}) => {
  const [searchTerm, setSearchTerm] = useState("");
  const [tierFilter, setTierFilter] = useState<string>("ALL");
  const [statusFilter, setStatusFilter] = useState<string>("ALL");

  const filteredPractices = practices.filter((p) => {
    const matchesSearch =
      searchTerm === "" ||
      p.name.toLowerCase().includes(searchTerm.toLowerCase()) ||
      p.legal_name?.toLowerCase().includes(searchTerm.toLowerCase()) ||
      p.website_url?.toLowerCase().includes(searchTerm.toLowerCase()) ||
      p.primary_phone?.toLowerCase().includes(searchTerm.toLowerCase());

    const matchesTier =
      tierFilter === "ALL" ||
      (tierFilter === "TIER_1" && p.tier === "TIER_1_ENTERPRISE") ||
      (tierFilter === "TIER_2" && p.tier === "TIER_2_HIGH_VALUE") ||
      (tierFilter === "TIER_3" && p.tier === "TIER_3_QUALIFIED") ||
      (tierFilter === "TIER_4" && p.tier === "TIER_4_UNVERIFIED");

    const matchesStatus =
      statusFilter === "ALL" || p.verification_status === statusFilter.toLowerCase();

    return matchesSearch && matchesTier && matchesStatus;
  });

  const getTierBadge = (tier?: string, score?: number) => {
    if (tier === "TIER_1_ENTERPRISE" || (score && score >= 85)) {
      return (
        <span className="inline-flex items-center rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-semibold text-indigo-700 ring-1 ring-inset ring-indigo-600/20">
          Tier 1 &bull; Enterprise
        </span>
      );
    }
    if (tier === "TIER_2_HIGH_VALUE" || (score && score >= 70)) {
      return (
        <span className="inline-flex items-center rounded-full bg-blue-50 px-2.5 py-0.5 text-xs font-semibold text-blue-700 ring-1 ring-inset ring-blue-600/20">
          Tier 2 &bull; High Value
        </span>
      );
    }
    if (tier === "TIER_3_QUALIFIED" || (score && score >= 50)) {
      return (
        <span className="inline-flex items-center rounded-full bg-amber-50 px-2.5 py-0.5 text-xs font-semibold text-amber-700 ring-1 ring-inset ring-amber-600/20">
          Tier 3 &bull; Qualified
        </span>
      );
    }
    return (
      <span className="inline-flex items-center rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-600">
        Tier 4 &bull; Unverified
      </span>
    );
  };

  const getVerificationIcon = (status: string) => {
    switch (status) {
      case "verified":
        return (
          <span title="Verified Record">
            <CheckCircle2 className="h-4 w-4 text-emerald-500" />
          </span>
        );
      case "in_review":
        return (
          <span title="In Review">
            <Clock className="h-4 w-4 text-amber-500" />
          </span>
        );
      default:
        return (
          <span title="Unverified">
            <AlertCircle className="h-4 w-4 text-slate-400" />
          </span>
        );
    }
  };

  return (
    <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
      {/* Controls Bar */}
      <div className="border-b border-slate-200 p-4 sm:flex sm:items-center sm:justify-between">
        <div className="relative flex-1 sm:max-w-md">
          <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3">
            <Search className="h-4 w-4 text-slate-400" />
          </div>
          <input
            type="text"
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            placeholder="Search practices, legal entities, websites, phones..."
            className="block w-full rounded-lg border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm placeholder-slate-400 shadow-sm focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
          />
        </div>

        <div className="mt-3 flex items-center space-x-3 sm:mt-0">
          <div className="flex items-center space-x-1.5 text-xs text-slate-500">
            <Filter className="h-3.5 w-3.5 text-slate-400" />
            <span>Tier:</span>
          </div>
          <select
            value={tierFilter}
            onChange={(e) => setTierFilter(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 shadow-sm focus:border-blue-500 focus:outline-none"
          >
            <option value="ALL">All Tiers</option>
            <option value="TIER_1">Tier 1 (Enterprise)</option>
            <option value="TIER_2">Tier 2 (High Value)</option>
            <option value="TIER_3">Tier 3 (Qualified)</option>
            <option value="TIER_4">Tier 4 (Unverified)</option>
          </select>

          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 shadow-sm focus:border-blue-500 focus:outline-none"
          >
            <option value="ALL">All Statuses</option>
            <option value="VERIFIED">Verified</option>
            <option value="IN_REVIEW">In Review</option>
            <option value="UNVERIFIED">Unverified</option>
          </select>
        </div>
      </div>

      {/* Table */}
      <div className="overflow-x-auto">
        <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
          <thead className="bg-slate-50 text-xs font-semibold uppercase tracking-wider text-slate-500">
            <tr>
              <th scope="col" className="px-6 py-3.5">
                Practice Entity
              </th>
              <th scope="col" className="px-6 py-3.5">
                Scale & Footprint
              </th>
              <th scope="col" className="px-6 py-3.5">
                Detected Tech Stack
              </th>
              <th scope="col" className="px-6 py-3.5">
                Lead Score
              </th>
              <th scope="col" className="px-6 py-3.5 text-right">
                Actions
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200 bg-white">
            {isLoading ? (
              <tr>
                <td colSpan={5} className="py-12 text-center text-slate-500">
                  <div className="flex justify-center items-center space-x-2">
                    <div className="h-5 w-5 animate-spin rounded-full border-2 border-blue-600 border-t-transparent" />
                    <span>Loading verified clinical leads...</span>
                  </div>
                </td>
              </tr>
            ) : filteredPractices.length === 0 ? (
              <tr>
                <td colSpan={5} className="py-12 text-center text-slate-500">
                  <p className="font-medium text-slate-700">No matching healthcare leads found</p>
                  <p className="text-xs text-slate-400 mt-1">
                    Try adjusting your search criteria or use CMS NPI Search above to ingest new leads.
                  </p>
                </td>
              </tr>
            ) : (
              filteredPractices.map((practice) => {
                const ehr = practice.detected_technologies?.ehr || [];
                const portal = practice.detected_technologies?.patient_portal || [];
                const sched = practice.detected_technologies?.online_scheduling || [];
                const allTech = [...ehr, ...portal, ...sched].slice(0, 3);

                return (
                  <tr
                    key={practice.id}
                    className="transition hover:bg-slate-50/80 cursor-pointer"
                    onClick={() => onSelectPractice(practice)}
                  >
                    <td className="px-6 py-4">
                      <div className="flex items-start space-x-3">
                        <div className="mt-0.5">{getVerificationIcon(practice.verification_status)}</div>
                        <div>
                          <div className="font-semibold text-slate-900 hover:text-blue-600">
                            {practice.name}
                          </div>
                          {practice.legal_name && practice.legal_name !== practice.name && (
                            <div className="text-xs text-slate-500">{practice.legal_name}</div>
                          )}
                          <div className="mt-1 flex items-center space-x-3 text-xs text-slate-400">
                            {safeExternalHref(practice.website_url) && (
                              <a
                                href={safeExternalHref(practice.website_url)}
                                target="_blank"
                                rel="noopener noreferrer"
                                onClick={(e) => e.stopPropagation()}
                                className="inline-flex items-center space-x-1 text-blue-600 hover:underline"
                              >
                                <span>{practice.website_url!.replace(/^https?:\/\/(www\.)?/, "")}</span>
                                <ExternalLink className="h-3 w-3" />
                              </a>
                            )}
                            {practice.primary_phone && (
                              <span className="inline-flex items-center space-x-1">
                                <Phone className="h-3 w-3 text-slate-400" />
                                <span>{practice.primary_phone}</span>
                              </span>
                            )}
                            {practice.primary_email && (
                              <span className="inline-flex items-center space-x-1">
                                <Mail className="h-3 w-3 text-slate-400" />
                                <span>{practice.primary_email}</span>
                              </span>
                            )}
                          </div>
                        </div>
                      </div>
                    </td>

                    <td className="px-6 py-4">
                      <div className="flex items-center space-x-2 text-slate-700">
                        <span className="font-semibold">{practice.provider_count ?? 1}</span>
                        <span className="text-xs text-slate-500">providers</span>
                        <span className="text-slate-300">&bull;</span>
                        <span className="font-semibold">{practice.location_count ?? 1}</span>
                        <span className="text-xs text-slate-500">sites</span>
                      </div>
                      {practice.employee_count && practice.employee_count > 0 && (
                        <div className="text-xs text-slate-400 mt-0.5">
                          {practice.employee_count} total staff
                        </div>
                      )}
                    </td>

                    <td className="px-6 py-4">
                      <div className="flex flex-wrap gap-1.5 max-w-xs">
                        {allTech.length > 0 ? (
                          allTech.map((tech, i) => (
                            <span
                              key={i}
                              className="inline-flex items-center rounded bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700"
                            >
                              <Server className="h-3 w-3 mr-1 text-slate-400" />
                              {tech}
                            </span>
                          ))
                        ) : (
                          <span className="text-xs text-slate-400 italic">No signals yet</span>
                        )}
                      </div>
                    </td>

                    <td className="px-6 py-4">
                      <div className="flex flex-col space-y-1">
                        <div className="flex items-center space-x-2">
                          <span className="text-lg font-bold text-slate-900">
                            {practice.lead_score ?? 60}
                          </span>
                          <span className="text-xs text-slate-400">/ 100</span>
                        </div>
                        {getTierBadge(practice.tier, practice.lead_score)}
                      </div>
                    </td>

                    <td className="px-6 py-4 text-right">
                      <div className="flex items-center justify-end space-x-2">
                        <button
                          onClick={(e) => {
                            e.stopPropagation();
                            onScorePractice(practice);
                          }}
                          title="Recalculate AI Lead Score"
                          className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-blue-600"
                        >
                          <Sparkles className="h-4 w-4" />
                        </button>
                        <button
                          onClick={(e) => {
                            e.stopPropagation();
                            onSelectPractice(practice);
                          }}
                          className="inline-flex items-center space-x-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 shadow-sm transition hover:bg-slate-50 hover:text-blue-600"
                        >
                          <span>Dossier</span>
                          <ChevronRight className="h-3.5 w-3.5" />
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
  );
};
