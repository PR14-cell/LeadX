"use client";

import React, { useState } from "react";
import { ArrowRight, Download, Upload } from "lucide-react";
import {
  CsvEnrichRowInput,
  Practice,
  batchEnrichNPIs,
  enrichUploadedCsv,
  exportToCsv,
} from "../lib/api";

interface BulkEnricherProps {
  onAddLeadsToGrid: (leads: Practice[]) => void;
  onViewGrid: () => void;
  onStatusChanged?: () => void;
}

const SAMPLE_NPIS = ["1098765432", "1184759302", "1928374650", "1483920194", "1678901234"];
const SAMPLE_CSV = `name,city,state,zip,phone,website,specialty
Midwest Heart Clinic,Chicago,IL,60611,312-555-0199,,Cardiology
Beacon Health Physicians,San Francisco,CA,94105,415-555-0192,,Primary Care`;

function splitCsvLine(line: string): string[] {
  const out: string[] = [];
  let cur = "";
  let inQuotes = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (ch === '"') {
      if (inQuotes && line[i + 1] === '"') {
        cur += '"';
        i++;
      } else {
        inQuotes = !inQuotes;
      }
    } else if (ch === "," && !inQuotes) {
      out.push(cur.trim());
      cur = "";
    } else {
      cur += ch;
    }
  }
  out.push(cur.trim());
  return out;
}

function parseCsvText(raw: string): CsvEnrichRowInput[] {
  const lines = raw
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean);
  if (lines.length < 2) return [];
  const headers = splitCsvLine(lines[0]).map((h) => h.toLowerCase().replace(/[^a-z0-9]/g, "_"));
  const colIdx = (...candidates: string[]) =>
    headers.findIndex((h) => candidates.some((c) => h.includes(c)));

  const nameI = colIdx("facility", "practice", "clinic", "name");
  const cityI = colIdx("city", "town");
  const stateI = colIdx("state", "province", "region");
  const zipI = colIdx("zip", "postal");
  const countryI = colIdx("country");
  const phoneI = colIdx("phone", "tel");
  const webI = colIdx("website", "url", "domain");
  const npiI = colIdx("npi");
  const specI = colIdx("specialty", "category", "taxonomy");

  const rows: CsvEnrichRowInput[] = [];
  for (const line of lines.slice(1, 101)) {
    const cells = splitCsvLine(line);
    const name = (nameI >= 0 ? cells[nameI] : cells[0]) || "";
    if (!name.trim()) continue;
    rows.push({
      name: name.trim(),
      city: cityI >= 0 ? cells[cityI] || undefined : undefined,
      state: stateI >= 0 ? cells[stateI] || undefined : undefined,
      postal_code: zipI >= 0 ? cells[zipI] || undefined : undefined,
      country: countryI >= 0 ? cells[countryI] || "US" : "US",
      phone: phoneI >= 0 ? cells[phoneI] || undefined : undefined,
      website_url: webI >= 0 ? cells[webI] || undefined : undefined,
      npi: npiI >= 0 ? cells[npiI] || undefined : undefined,
      specialty: specI >= 0 ? cells[specI] || undefined : undefined,
    });
  }
  return rows;
}

export const BulkEnricher: React.FC<BulkEnricherProps> = ({
  onAddLeadsToGrid,
  onViewGrid,
  onStatusChanged,
}) => {
  const [mode, setMode] = useState<"npi" | "csv">("npi");
  const [rawInput, setRawInput] = useState("");
  const [csvText, setCsvText] = useState("");
  const [scrapeWebsites, setScrapeWebsites] = useState(true);
  const [isProcessing, setIsProcessing] = useState(false);
  const [enrichedResults, setEnrichedResults] = useState<Practice[]>([]);

  const parsedNpis = Array.from(
    new Set(
      rawInput
        .split(/[\n,\s]+/)
        .map((s) => s.trim())
        .filter((s) => /^\d{10}$/.test(s))
    )
  );

  const parsedCsvRows = parseCsvText(csvText);

  const handleStartNpiBatch = async () => {
    if (parsedNpis.length === 0) {
      alert("Enter at least one 10-digit NPI number.");
      return;
    }

    setIsProcessing(true);
    setEnrichedResults([]);

    try {
      const results = await batchEnrichNPIs(parsedNpis);
      setEnrichedResults(results);
      const saveable = results.filter(
        (r) => r.enrichment_status !== "lookup_failed" && r.enrichment_status !== "not_found"
      );
      if (saveable.length > 0) {
        onAddLeadsToGrid(saveable);
      }
      onStatusChanged?.();
    } catch (err) {
      onStatusChanged?.();
      alert(err instanceof Error ? err.message : "Batch lookup failed.");
    } finally {
      setIsProcessing(false);
    }
  };

  const handleCsvFile = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      setCsvText(String(reader.result || ""));
    };
    reader.readAsText(file);
  };

  const handleStartCsvEnrich = async () => {
    if (parsedCsvRows.length === 0) {
      alert("Upload or paste CSV rows with a header row (e.g. name, city, state).");
      return;
    }

    setIsProcessing(true);
    setEnrichedResults([]);
    try {
      const res = await enrichUploadedCsv({
        rows: parsedCsvRows,
        scrape_websites: scrapeWebsites,
        ai_cross_reference: true,
      });
      setEnrichedResults(res.items);
      onAddLeadsToGrid(res.items);
    } catch (err) {
      alert(err instanceof Error ? err.message : "CSV enrichment failed. Check backend server status.");
    } finally {
      setIsProcessing(false);
    }
  };

  return (
    <div className="space-y-5 max-w-4xl">
      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-2">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-zinc-900">
            Bulk lookup &amp; CSV enrich
          </h1>
          <p className="mt-1 text-[13px] text-zinc-500">
            Look up 10-digit NPIs or upload a clinic CSV to enrich NPIs, websites, and emails.
          </p>
        </div>

        <div className="inline-flex rounded-md border border-zinc-200 bg-white p-0.5 text-xs">
          <button
            type="button"
            onClick={() => setMode("npi")}
            className={`rounded px-2.5 py-1 font-medium transition-colors ${
              mode === "npi" ? "bg-zinc-900 text-white" : "text-zinc-600 hover:text-zinc-900"
            }`}
          >
            NPI list
          </button>
          <button
            type="button"
            onClick={() => setMode("csv")}
            className={`rounded px-2.5 py-1 font-medium transition-colors ${
              mode === "csv" ? "bg-zinc-900 text-white" : "text-zinc-600 hover:text-zinc-900"
            }`}
          >
            CSV file upload
          </button>
        </div>
      </div>

      <div className="rounded-md border border-zinc-200 bg-zinc-50 px-3.5 py-2 text-[11px] text-zinc-600">
        <strong className="text-zinc-800">Recommended batch sizes &amp; rate limits:</strong>{" "}
        Submit <strong>10–50 NPIs</strong> per lookup (max <strong>100 CSV rows</strong> per run).
        Outbound CMS NPPES and website requests are automatically paced (~2 req/s per API host, 1
        concurrent per domain) with exponential backoff on HTTP 429/503.
      </div>

      {mode === "npi" ? (
        <div className="rounded-lg border border-zinc-200 bg-white p-5 space-y-3">
          <div className="flex items-center justify-between text-xs">
            <span className="font-medium text-zinc-700">NPI numbers</span>
            <button
              type="button"
              onClick={() => setRawInput(SAMPLE_NPIS.join("\n"))}
              className="text-zinc-600 hover:text-zinc-900 underline decoration-zinc-300"
            >
              Load sample NPIs
            </button>
          </div>

          <textarea
            rows={6}
            placeholder={"1098765432\n1184759302\n1928374650"}
            value={rawInput}
            onChange={(e) => setRawInput(e.target.value)}
            className="w-full rounded-md border border-zinc-300 bg-white p-3 font-mono text-xs text-zinc-900 placeholder-zinc-400 focus:border-zinc-900 focus:outline-none"
          />

          <div className="flex items-center justify-between pt-2 text-xs">
            <span className="text-zinc-500 tabular-nums">{parsedNpis.length} valid NPIs</span>
            <button
              type="button"
              onClick={handleStartNpiBatch}
              disabled={isProcessing || parsedNpis.length === 0}
              className="rounded-md bg-zinc-900 px-4 py-1.5 text-xs font-medium text-white hover:bg-zinc-800 disabled:opacity-50"
            >
              {isProcessing ? "Looking up..." : "Run lookup"}
            </button>
          </div>
        </div>
      ) : (
        <div className="rounded-lg border border-zinc-200 bg-white p-5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <label className="inline-flex items-center space-x-2 cursor-pointer rounded-md border border-zinc-200 bg-zinc-50 px-3 py-1.5 font-medium text-zinc-700 hover:bg-zinc-100">
              <Upload className="h-3.5 w-3.5 text-zinc-500" />
              <span>Choose .csv file</span>
              <input type="file" accept=".csv,text/csv" onChange={handleCsvFile} className="hidden" />
            </label>
            <button
              type="button"
              onClick={() => setCsvText(SAMPLE_CSV)}
              className="text-zinc-600 hover:text-zinc-900 underline decoration-zinc-300"
            >
              Load sample CSV
            </button>
          </div>

          <textarea
            rows={6}
            placeholder={"name,city,state,zip,phone,website,specialty\nMidwest Heart Clinic,Chicago,IL,60611,312-555-0199,,Cardiology"}
            value={csvText}
            onChange={(e) => setCsvText(e.target.value)}
            className="w-full rounded-md border border-zinc-300 bg-white p-3 font-mono text-xs text-zinc-900 placeholder-zinc-400 focus:border-zinc-900 focus:outline-none"
          />

          <div className="flex flex-wrap items-center justify-between gap-2 pt-2 text-xs">
            <div className="flex items-center space-x-4">
              <span className="text-zinc-500 tabular-nums">{parsedCsvRows.length} rows ready</span>
              <label className="inline-flex items-center space-x-1.5 text-zinc-700 cursor-pointer">
                <input
                  type="checkbox"
                  checked={scrapeWebsites}
                  onChange={(e) => setScrapeWebsites(e.target.checked)}
                  className="rounded border-zinc-300 text-zinc-900"
                />
                <span>Find websites &amp; scrape emails</span>
              </label>
            </div>
            <button
              type="button"
              onClick={handleStartCsvEnrich}
              disabled={isProcessing || parsedCsvRows.length === 0}
              className="rounded-md bg-zinc-900 px-4 py-1.5 text-xs font-medium text-white hover:bg-zinc-800 disabled:opacity-50"
            >
              {isProcessing ? "Enriching..." : "Enrich & dedupe CSV"}
            </button>
          </div>
        </div>
      )}

      {enrichedResults.length > 0 && (() => {
        const failedCount = enrichedResults.filter(
          (r) => r.enrichment_status === "lookup_failed"
        ).length;
        const notFoundCount = enrichedResults.filter(
          (r) => r.enrichment_status === "not_found"
        ).length;
        const savedCount = enrichedResults.length - failedCount - notFoundCount;
        const bannerParts: string[] = [];
        if (savedCount > 0 || (failedCount === 0 && notFoundCount === 0)) {
          bannerParts.push(
            `${savedCount} ${savedCount === 1 ? "record" : "records"} loaded & saved`
          );
        } else {
          bannerParts.push("0 saved");
        }
        if (notFoundCount > 0) bannerParts.push(`${notFoundCount} not found`);
        if (failedCount > 0) bannerParts.push(`${failedCount} failed`);
        const bannerClass =
          savedCount === 0 && failedCount > 0
            ? "bg-rose-50 text-rose-800 border-rose-200"
            : failedCount > 0 || notFoundCount > 0
              ? "bg-amber-50 text-amber-900 border-amber-200"
              : "bg-zinc-50 text-zinc-900 border-zinc-200";
        return (
        <div className="rounded-lg border border-zinc-200 bg-white overflow-hidden">
          <div className={`flex flex-wrap items-center justify-between gap-2 border-b px-4 py-2.5 text-xs ${bannerClass}`}>
            <span className="font-medium">
              {bannerParts.join(", ")}
            </span>
            <div className="flex items-center space-x-2">
              <button
                onClick={() => exportToCsv(enrichedResults)}
                className="inline-flex items-center space-x-1 rounded-md border border-zinc-200 bg-white px-2.5 py-1 font-medium text-zinc-700 hover:bg-zinc-50"
              >
                <Download className="h-3 w-3" />
                <span>CSV</span>
              </button>
              <button
                onClick={onViewGrid}
                className="inline-flex items-center space-x-1 rounded-md bg-zinc-900 px-2.5 py-1 font-medium text-white hover:bg-zinc-800"
              >
                <span>Open saved leads</span>
                <ArrowRight className="h-3 w-3" />
              </button>
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-zinc-200 text-left text-xs">
              <thead className="bg-zinc-50/50 text-[11px] font-medium uppercase text-zinc-500">
                <tr>
                  <th className="px-4 py-2.5">Name</th>
                  <th className="px-4 py-2.5">NPI</th>
                  <th className="px-4 py-2.5">Status / Contact</th>
                  <th className="px-4 py-2.5">Location</th>
                  <th className="px-4 py-2.5">Score</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-100">
                {enrichedResults.map((lead) => (
                  <tr key={lead.id} className="hover:bg-zinc-50">
                    <td className="px-4 py-2.5 font-medium text-zinc-900">
                      <div>{lead.name}</div>
                      {lead.service_recommendations && lead.service_recommendations.length > 0 && (
                        <div className="text-[10px] font-normal text-zinc-500 mt-0.5">
                          {lead.service_recommendations.slice(0, 2).join(" · ")}
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-2.5 font-mono text-zinc-500">{lead.npi || "—"}</td>
                    <td className="px-4 py-2.5 text-zinc-700 min-w-[240px] max-w-md align-top">
                      {lead.enrichment_status && (
                        <span
                          className={`inline-block rounded px-1.5 py-0.5 text-[10px] font-medium mr-1.5 ${
                            lead.enrichment_status === "verified"
                              ? "bg-emerald-50 text-emerald-700"
                              : lead.enrichment_status === "partially_enriched"
                                ? "bg-teal-50 text-teal-700"
                                : lead.enrichment_status === "not_found"
                                  ? "bg-zinc-100 text-zinc-600"
                                  : "bg-rose-50 text-rose-700"
                          }`}
                        >
                          {lead.enrichment_status}
                        </span>
                      )}
                      {lead.enrichment_error ? (
                        <span
                          title={lead.enrichment_error}
                          className="block mt-1 text-[11px] leading-snug text-rose-700 whitespace-normal break-words"
                        >
                          {lead.enrichment_error}
                        </span>
                      ) : (
                        <span className="break-all">
                          {lead.primary_email || lead.website_url || "—"}
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-2.5 text-zinc-600">
                      {[lead.city, lead.state].filter(Boolean).join(", ") || "—"}
                    </td>
                    <td className="px-4 py-2.5 tabular-nums text-zinc-900">
                      {lead.lead_score != null ? (
                        <div>
                          <span>{lead.lead_score} / 100</span>
                          {(lead.verification_score != null || lead.rcm_opportunity_score != null) && (
                            <div className="text-[10px] text-zinc-500">
                              {lead.verification_score != null ? `V:${Math.round(lead.verification_score)}` : ""}
                              {lead.verification_score != null && lead.rcm_opportunity_score != null ? " · " : ""}
                              {lead.rcm_opportunity_score != null ? `RCM:${Math.round(lead.rcm_opportunity_score)}` : ""}
                            </div>
                          )}
                        </div>
                      ) : (
                        "—"
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
        );
      })()}
    </div>
  );
};
