"use client";

import React, { useEffect, useState } from "react";
import { Copy, Check, ExternalLink, KeyRound } from "lucide-react";

interface ApiSnippetsViewProps {
  onOpenConnections?: () => void;
}

const DEFAULT_BASE_ORIGIN =
  (typeof process !== "undefined" && process.env.NEXT_PUBLIC_API_BASE_URL) ||
  "http://localhost:3000";

export const ApiSnippetsView: React.FC<ApiSnippetsViewProps> = ({ onOpenConnections }) => {
  const [baseOrigin, setBaseOrigin] = useState<string>(DEFAULT_BASE_ORIGIN.replace(/\/$/, ""));
  const [copiedIndex, setCopiedIndex] = useState<string | null>(null);

  useEffect(() => {
    if (typeof window !== "undefined" && window.location?.origin) {
      setBaseOrigin(window.location.origin.replace(/\/$/, ""));
    }
  }, []);

  const apiRoot = `${baseOrigin}/api/v1`;
  const openApiUrl = `${apiRoot}/openapi.json`;

  const discoverCurl = `curl -X POST "${apiRoot}/research/discover" \\
  -H "Authorization: Bearer <ACCESS_TOKEN>" \\
  -H "Content-Type: application/json" \\
  -d '{
    "category": "Cardiology",
    "country": "US",
    "state": "IL",
    "city": "Chicago",
    "postal_code": "60611",
    "office_size": "any",
    "limit": 25
  }'`;

  const discoverPython = `import requests

resp = requests.post(
    "${apiRoot}/research/discover",
    headers={"Authorization": "Bearer <ACCESS_TOKEN>"},
    json={
        "category": "Cardiology",
        "country": "US",
        "state": "IL",
        "city": "Chicago",
        "postal_code": "60611",
        "limit": 25,
    },
    timeout=120,
)
resp.raise_for_status()
data = resp.json()
print(data["total_count"], data["items"])`;

  const npiCurl = `# Search CMS NPPES Registry directly
curl -X POST "${apiRoot}/research/npi/search" \\
  -H "Authorization: Bearer <ACCESS_TOKEN>" \\
  -H "Content-Type: application/json" \\
  -d '{
    "state": "IL",
    "city": "Chicago",
    "taxonomy_description": "Cardiology",
    "limit": 20
  }'

# Lookup single 10-digit NPI
curl "${apiRoot}/research/npi/lookup/1234567890" \\
  -H "Authorization: Bearer <ACCESS_TOKEN>"

# Batch enrich up to 50 NPIs at once
curl -X POST "${apiRoot}/research/npi/batch-enrich" \\
  -H "Authorization: Bearer <ACCESS_TOKEN>" \\
  -H "Content-Type: application/json" \\
  -d '{"npis": ["1234567890"], "enrich_ehr": true, "enrich_ai_score": true}'`;

  const verifyCurl = `# Cross-reference practice record against CMS NPPES + web sample
curl -X POST "${apiRoot}/research/ai-cross-reference" \\
  -H "Authorization: Bearer <ACCESS_TOKEN>" \\
  -H "Content-Type: application/json" \\
  -d '{
    "npi": "1234567890",
    "practice_name": "Midwest Heart Clinic",
    "city": "Chicago",
    "state": "IL",
    "phone": "312-555-0199",
    "website_url": "https://midwestheartclinic.com"
  }'

# Opt-in live site inspection (emails, MX, booking CTA, providers)
curl -X POST "${apiRoot}/research/deep-inspect" \\
  -H "Authorization: Bearer <ACCESS_TOKEN>" \\
  -H "Content-Type: application/json" \\
  -d '{"website_url": "https://midwestheartclinic.com"}'`;

  const authCurl = `curl -X POST "${apiRoot}/auth/login" \\
  -H "Content-Type: application/json" \\
  -d '{"email": "admin@example.com", "password": "<YOUR_PASSWORD>"}'`;

  const sampleResponse = `{
  "query_summary": "Cardiology in Chicago, IL, US #60611",
  "source_mode": "live_google_maps_npi_ai",
  "total_count": 5,
  "emails_found": 3,
  "duplicates_removed": 1,
  "items": [
    {
      "facility_name": "Midwest Heart Clinic",
      "provider_name": "Dr. Priya Patel, MD",
      "npi": "1234567890",
      "primary_phone": "(312) 555-0199",
      "phone_type": "likely_direct",
      "email": "appointments@midwestheartclinic.com",
      "email_mx_valid": true,
      "website_url": "https://midwestheartclinic.com",
      "website_match_score": 85,
      "website_match_status": "verified_match",
      "lead_score": 84.5,
      "verification_score": 88.0,
      "rcm_opportunity_score": 76.0
    }
  ]
}`;

  const sections = [
    { key: "curl", label: "cURL — Search & cross-reference", code: discoverCurl },
    { key: "python", label: "Python (requests) — Search & cross-reference", code: discoverPython },
    { key: "npi", label: "CMS NPPES Lookup & Batch Enrich", code: npiCurl },
    { key: "verify", label: "Verification & Deep Site Inspection", code: verifyCurl },
    { key: "sample", label: "Sample JSON Response (/research/discover)", code: sampleResponse },
  ];

  const handleCopy = (code: string, key: string) => {
    if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(code).catch(() => {});
    } else if (typeof document !== "undefined") {
      const ta = document.createElement("textarea");
      ta.value = code;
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
    setCopiedIndex(key);
    setTimeout(() => setCopiedIndex(null), 1800);
  };

  return (
    <div className="space-y-5 max-w-4xl">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-zinc-900">REST API</h1>
          <p className="mt-1 text-[13px] text-zinc-500">
            Live base URL: <code className="font-mono text-zinc-800">{apiRoot}</code>
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => handleCopy(openApiUrl, "openapi")}
            className="inline-flex items-center space-x-1.5 rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50"
          >
            {copiedIndex === "openapi" ? (
              <Check className="h-3.5 w-3.5 text-emerald-600" />
            ) : (
              <Copy className="h-3.5 w-3.5 text-zinc-500" />
            )}
            <span>{copiedIndex === "openapi" ? "Spec URL copied" : "Copy OpenAPI URL"}</span>
          </button>
          <a
            href={openApiUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center space-x-1.5 rounded-md bg-zinc-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-zinc-800"
          >
            <span>OpenAPI 3.0 Spec</span>
            <ExternalLink className="h-3 w-3" />
          </a>
        </div>
      </div>

      {/* Authentication & API Keys Setup Note */}
      <div className="rounded-lg border border-zinc-200 bg-zinc-50/70 p-4 space-y-2.5 text-xs text-zinc-700">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="font-semibold text-zinc-900">
            Getting your <code className="font-mono">&lt;ACCESS_TOKEN&gt;</code>
          </div>
          {onOpenConnections && (
            <button
              type="button"
              onClick={onOpenConnections}
              className="inline-flex items-center space-x-1 rounded border border-zinc-300 bg-white px-2.5 py-1 text-[11px] font-medium text-zinc-800 hover:bg-zinc-50"
            >
              <KeyRound className="h-3 w-3 text-zinc-500" />
              <span>Open API Keys</span>
            </button>
          )}
        </div>
        <p className="text-zinc-600">
          Provider keys (CMS NPPES, Google Maps, Gemini, OpenAI) are configured privately in{" "}
          <strong>API Keys</strong> — callers authenticate to LeadX with a short-lived JWT returned
          as <code className="font-mono">access_token</code> by{" "}
          <code className="font-mono">POST /api/v1/auth/login</code>. Import{" "}
          <code className="font-mono">{openApiUrl}</code> directly into Postman or n8n.
        </p>
        <div className="relative rounded border border-zinc-200 bg-white">
          <pre className="p-3 text-[11px] font-mono text-zinc-800 overflow-x-auto leading-relaxed">
            <code>{authCurl}</code>
          </pre>
          <button
            type="button"
            onClick={() => handleCopy(authCurl, "auth")}
            className="absolute right-2 top-2 inline-flex items-center space-x-1 rounded border border-zinc-200 bg-white px-2 py-0.5 text-[10px] font-medium text-zinc-600 hover:bg-zinc-50"
          >
            {copiedIndex === "auth" ? (
              <Check className="h-3 w-3 text-emerald-600" />
            ) : (
              <Copy className="h-3 w-3" />
            )}
            <span>{copiedIndex === "auth" ? "Copied" : "Copy"}</span>
          </button>
        </div>
      </div>

      {/* Code Snippets */}
      <div className="space-y-4">
        {sections.map((snippet) => (
          <div
            key={snippet.key}
            className="rounded-lg border border-zinc-200 bg-white overflow-hidden"
          >
            <div className="flex items-center justify-between border-b border-zinc-200 px-4 py-2 bg-zinc-50">
              <span className="text-xs font-medium text-zinc-700">{snippet.label}</span>
              <button
                type="button"
                onClick={() => handleCopy(snippet.code, snippet.key)}
                className="inline-flex items-center space-x-1 rounded border border-zinc-200 bg-white px-2 py-1 text-[11px] font-medium text-zinc-700 hover:bg-zinc-50"
              >
                {copiedIndex === snippet.key ? (
                  <>
                    <Check className="h-3 w-3 text-emerald-600" />
                    <span>Copied</span>
                  </>
                ) : (
                  <>
                    <Copy className="h-3 w-3" />
                    <span>Copy</span>
                  </>
                )}
              </button>
            </div>
            <pre className="p-4 text-xs font-mono text-zinc-800 bg-zinc-950/5 overflow-x-auto leading-relaxed">
              <code>{snippet.code}</code>
            </pre>
          </div>
        ))}
      </div>

      {/* Error Codes Reference */}
      <div className="rounded-lg border border-zinc-200 bg-white overflow-hidden">
        <div className="border-b border-zinc-200 bg-zinc-50 px-4 py-2 text-xs font-semibold text-zinc-900">
          Common HTTP Error Codes
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-zinc-100 text-left text-xs">
            <thead className="text-[11px] text-zinc-500 bg-zinc-50/50">
              <tr>
                <th className="px-4 py-2 font-medium w-24">Status</th>
                <th className="px-4 py-2 font-medium w-40">Meaning</th>
                <th className="px-4 py-2 font-medium">Recommended Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-100 text-zinc-700">
              <tr>
                <td className="px-4 py-2 font-mono font-semibold text-rose-700">401</td>
                <td className="px-4 py-2 font-medium">Unauthorized</td>
                <td className="px-4 py-2">
                  Token missing, expired, or invalid. Re-authenticate via{" "}
                  <code className="font-mono">/auth/login</code> and refresh your Bearer header.
                </td>
              </tr>
              <tr>
                <td className="px-4 py-2 font-mono font-semibold text-amber-700">429</td>
                <td className="px-4 py-2 font-medium">Rate Limited</td>
                <td className="px-4 py-2">
                  LeadX per-minute limit or upstream quota hit. Honor{" "}
                  <code className="font-mono">Retry-After</code> and switch large sweeps to{" "}
                  <code className="font-mono">POST /research/runs</code>.
                </td>
              </tr>
              <tr>
                <td className="px-4 py-2 font-mono font-semibold text-zinc-900">500</td>
                <td className="px-4 py-2 font-medium">Internal Server Error</td>
                <td className="px-4 py-2">
                  Unexpected backend failure. Check server logs, confirm upstream keys in{" "}
                  <strong>API Keys</strong>, and retry with a smaller batch.
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
