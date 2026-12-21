"use client";

import React, { useState } from "react";
import { Copy, Check } from "lucide-react";

export const ApiSnippetsView: React.FC = () => {
  const [copiedIndex, setCopiedIndex] = useState<number | null>(null);

  const curlCode = `curl -X POST "http://localhost:3000/api/v1/research/discover" \\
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

  const pythonCode = `import requests

resp = requests.post(
    "http://localhost:3000/api/v1/research/discover",
    headers={"Authorization": "Bearer <ACCESS_TOKEN>"},
    json={
        "category": "Cardiology",
        "country": "US",
        "state": "IL",
        "postal_code": "60611",
        "limit": 25,
    },
)
data = resp.json()
print(data["total_count"], data["items"])`;

  const snippets = [
    { label: "cURL — Search & cross-reference", code: curlCode },
    { label: "Python (requests)", code: pythonCode },
  ];

  const handleCopy = (code: string, index: number) => {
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
    setCopiedIndex(index);
    setTimeout(() => setCopiedIndex(null), 1800);
  };

  return (
    <div className="space-y-5 max-w-4xl">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-zinc-900">REST API</h1>
        <p className="mt-1 text-[13px] text-zinc-500">
          Direct HTTP endpoints for practice search, CMS NPPES lookup, and verification checks.
        </p>
      </div>

      <div className="space-y-4">
        {snippets.map((snippet, idx) => (
          <div
            key={idx}
            className="rounded-lg border border-zinc-200 bg-white overflow-hidden"
          >
            <div className="flex items-center justify-between border-b border-zinc-200 px-4 py-2 bg-zinc-50">
              <span className="text-xs font-medium text-zinc-700">{snippet.label}</span>
              <button
                onClick={() => handleCopy(snippet.code, idx)}
                className="inline-flex items-center space-x-1 rounded border border-zinc-200 bg-white px-2 py-1 text-[11px] font-medium text-zinc-700 hover:bg-zinc-50"
              >
                {copiedIndex === idx ? (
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
    </div>
  );
};
