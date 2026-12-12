"use client";

import React, { useState } from "react";
import { X, CheckSquare, Square } from "lucide-react";
import { Practice, exportCustomColumnsCsv, downloadExcelReport } from "../lib/api";

interface ExportColumnModalProps {
  isOpen: boolean;
  onClose: () => void;
  practices: Practice[];
}

const AVAILABLE_COLUMNS = [
  { id: "name", label: "Facility Name", group: "Identity" },
  { id: "provider_name", label: "Provider Name", group: "Identity" },
  { id: "legal_name", label: "Legal Entity", group: "Identity" },
  { id: "npi", label: "NPI Number", group: "Identity" },
  { id: "specialty", label: "Specialty", group: "Clinical" },
  { id: "providers", label: "No. of Users", group: "Clinical" },
  { id: "locations", label: "Locations", group: "Clinical" },
  { id: "address", label: "Street Address", group: "Location" },
  { id: "city", label: "City", group: "Location" },
  { id: "state", label: "State / Province", group: "Location" },
  { id: "country", label: "Country", group: "Location" },
  { id: "postal_code", label: "ZIP / Postal Code", group: "Location" },
  { id: "google_rating", label: "Google Rating", group: "Rating" },
  { id: "reviews_count", label: "Reviews Count", group: "Rating" },
  { id: "phone", label: "Phone", group: "Contact" },
  { id: "phone_type", label: "Phone Type (8-Class)", group: "Contact" },
  { id: "phone_confidence", label: "Phone Confidence", group: "Contact" },
  { id: "ownership_type", label: "Ownership Classification", group: "Identity" },
  { id: "enumeration_date", label: "Opened / NPI Date", group: "Identity" },
  { id: "provider_npi_enumeration_date", label: "Provider NPI-1 Date", group: "Identity" },
  { id: "organization_npi_enumeration_date", label: "Org NPI-2 Date", group: "Identity" },
  { id: "confirmed_opening_date", label: "Confirmed Opening Date", group: "Identity" },
  { id: "estimated_opening_period", label: "Est. Opening Period", group: "Identity" },
  { id: "recency_confidence", label: "Recency Confidence", group: "Verify" },
  { id: "domain_registered_date", label: "Domain Registered Date", group: "Identity" },
  { id: "domain_age_days", label: "Domain Age (Days)", group: "Identity" },
  { id: "email", label: "Email", group: "Contact" },
  { id: "website", label: "Website", group: "Contact" },
  { id: "website_footprint", label: "Website Footprint", group: "Signals" },
  { id: "site_status", label: "Site Status", group: "Signals" },
  { id: "page_title", label: "Site Title", group: "Signals" },
  { id: "booking_cta_found", label: "Booking CTA", group: "Signals" },
  { id: "address_provider_density", label: "Address Provider Density", group: "Signals" },
  { id: "shared_director_count", label: "Shared Director Clinics", group: "Signals" },
  { id: "chain_matched", label: "Chain Flag", group: "Signals" },
  { id: "priority_reasons", label: "Priority Signals", group: "Signals" },
  { id: "yelp", label: "Yelp", group: "Social" },
  { id: "linkedin", label: "LinkedIn", group: "Social" },
  { id: "facebook", label: "Facebook", group: "Social" },
  { id: "ai_confidence", label: "Match Confidence %", group: "Verify" },
  { id: "verification_score", label: "Verification Score", group: "Verify" },
  { id: "rcm_opportunity_score", label: "RCM Opportunity Score", group: "Score" },
  { id: "lead_score", label: "Lead Score", group: "Score" },
  { id: "service_recommendations", label: "Service Recommendations", group: "Score" },
  { id: "ehr", label: "EHR Software", group: "Tech" },
  { id: "portal", label: "Patient Portal", group: "Tech" },
  { id: "outreach_status", label: "Status", group: "Outreach" },
];

export const ExportColumnModal: React.FC<ExportColumnModalProps> = ({
  isOpen,
  onClose,
  practices,
}) => {
  const [selectedColumns, setSelectedColumns] = useState<string[]>([
    "name",
    "provider_name",
    "specialty",
    "npi",
    "enumeration_date",
    "phone",
    "phone_type",
    "email",
    "address",
    "city",
    "state",
    "postal_code",
    "website",
    "website_footprint",
    "google_rating",
    "reviews_count",
    "providers",
    "address_provider_density",
    "priority_reasons",
    "ai_confidence",
    "ehr",
  ]);

  if (!isOpen) return null;

  const toggleColumn = (id: string) => {
    setSelectedColumns((prev) =>
      prev.includes(id) ? prev.filter((c) => c !== id) : [...prev, id]
    );
  };

  const handleExportCsv = () => {
    exportCustomColumnsCsv(practices, selectedColumns);
    onClose();
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-zinc-900/35 p-4">
      <div className="w-full max-w-xl rounded-lg border border-zinc-200 bg-white shadow-xl overflow-hidden flex flex-col">
        <div className="flex items-center justify-between border-b border-zinc-200 px-5 py-3.5">
          <div>
            <h3 className="font-semibold text-zinc-900 text-sm">
              Export columns ({selectedColumns.length}/{AVAILABLE_COLUMNS.length})
            </h3>
            <p className="text-xs text-zinc-500">Pick which columns to include in CSV export.</p>
          </div>
          <button onClick={onClose} className="rounded p-1 text-zinc-400 hover:text-zinc-700">
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="p-5 space-y-3 max-h-[60vh] overflow-y-auto">
          <div className="flex items-center justify-end space-x-3 text-xs pb-2 border-b border-zinc-100">
            <button
              type="button"
              onClick={() => setSelectedColumns(AVAILABLE_COLUMNS.map((c) => c.id))}
              className="text-zinc-700 font-medium hover:underline"
            >
              Select all
            </button>
            <button
              type="button"
              onClick={() => setSelectedColumns(["name", "provider_name", "phone", "address"])}
              className="text-zinc-500 hover:underline"
            >
              Reset
            </button>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            {AVAILABLE_COLUMNS.map((col) => {
              const isChecked = selectedColumns.includes(col.id);
              return (
                <button
                  key={col.id}
                  type="button"
                  onClick={() => toggleColumn(col.id)}
                  className={`flex items-center justify-between rounded-md p-2 text-left border text-xs transition ${
                    isChecked
                      ? "border-zinc-900 bg-zinc-50 text-zinc-900 font-medium"
                      : "border-zinc-200 bg-white text-zinc-600 hover:bg-zinc-50"
                  }`}
                >
                  <div className="flex items-center space-x-2">
                    {isChecked ? (
                      <CheckSquare className="h-3.5 w-3.5 text-zinc-900 shrink-0" />
                    ) : (
                      <Square className="h-3.5 w-3.5 text-zinc-400 shrink-0" />
                    )}
                    <span>{col.label}</span>
                  </div>
                  <span className="text-[10px] text-zinc-400">{col.group}</span>
                </button>
              );
            })}
          </div>
        </div>

        <div className="flex items-center justify-between border-t border-zinc-200 bg-zinc-50 px-5 py-3">
          <span className="text-xs text-zinc-500">{practices.length} rows</span>

          <div className="flex items-center space-x-2">
            <button
              onClick={handleExportCsv}
              className="rounded-md bg-zinc-900 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-zinc-800"
            >
              Download CSV
            </button>
            <button
              onClick={() => {
                downloadExcelReport(practices);
                onClose();
              }}
              className="rounded-md border border-zinc-300 bg-white px-3.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-100"
            >
              Excel (.xlsx)
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
