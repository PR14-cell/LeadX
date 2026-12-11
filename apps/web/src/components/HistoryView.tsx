"use client";

import React from "react";
import { RefreshCw, Trash2, ArrowRight } from "lucide-react";
import { SearchHistoryItem } from "../lib/api";

interface HistoryViewProps {
  items: SearchHistoryItem[];
  warmingCache?: boolean;
  refreshing?: boolean;
  onLoadRun: (runId: string) => void;
  onRevalidateRun: (item: SearchHistoryItem) => void;
  onDeleteRun: (runId: string) => void;
  onRefreshList: () => void;
  onWarmCache?: () => void;
}

export const HistoryView: React.FC<HistoryViewProps> = ({
  items,
  warmingCache = false,
  refreshing = false,
  onLoadRun,
  onRevalidateRun,
  onDeleteRun,
  onRefreshList,
  onWarmCache,
}) => {
  return (
    <div className="space-y-4 max-w-5xl">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-zinc-900">Search history</h1>
          <p className="text-xs text-zinc-500 mt-0.5">
            Cached queries load instantly without re-scraping. Revalidate when you want fresh data.
          </p>
        </div>

        <div className="flex items-center space-x-2">
          {onWarmCache && items.length > 0 && (
            <button
              onClick={onWarmCache}
              disabled={warmingCache}
              title="Slowly refresh the 3 most recent queries sequentially with extra delay to avoid rate limits"
              className="inline-flex items-center space-x-1.5 rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 text-zinc-500 ${warmingCache ? "animate-spin" : ""}`} />
              <span>{warmingCache ? "Warming cache..." : "Warm cache (slow)"}</span>
            </button>
          )}
          <button
            onClick={onRefreshList}
            disabled={refreshing}
            className="inline-flex items-center space-x-1.5 rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 text-zinc-500 ${refreshing ? "animate-spin" : ""}`} />
            <span>{refreshing ? "Refreshing..." : "Refresh"}</span>
          </button>
        </div>
      </div>

      <div className="overflow-hidden rounded-lg border border-zinc-200 bg-white">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-zinc-200 text-left text-xs">
            <thead className="bg-zinc-50 text-[11px] font-medium uppercase tracking-wider text-zinc-500">
              <tr>
                <th className="px-4 py-2.5">Query</th>
                <th className="px-4 py-2.5">Region</th>
                <th className="px-4 py-2.5">Results</th>
                <th className="px-4 py-2.5">Emails</th>
                <th className="px-4 py-2.5">Dupes</th>
                <th className="px-4 py-2.5">Source</th>
                <th className="px-4 py-2.5">When</th>
                <th className="px-4 py-2.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-100">
              {items.length === 0 ? (
                <tr>
                  <td colSpan={8} className="py-12 text-center text-zinc-400">
                    No search history yet. Run a search to cache results here.
                  </td>
                </tr>
              ) : (
                items.map((item) => (
                  <tr key={item.id} className="hover:bg-zinc-50/80">
                    <td className="px-4 py-2.5">
                      <div className="font-medium text-zinc-900">{item.query_summary}</div>
                      <div className="text-[11px] text-zinc-400">
                        {item.category} &middot; {item.office_size}
                      </div>
                    </td>
                    <td className="px-4 py-2.5 text-zinc-600">
                      {[item.city, item.state, item.country, item.postal_code]
                        .filter(Boolean)
                        .join(", ")}
                    </td>
                    <td className="px-4 py-2.5 tabular-nums font-medium text-zinc-900">
                      {item.total_count}
                    </td>
                    <td className="px-4 py-2.5 tabular-nums text-zinc-700">
                      {item.emails_found}
                    </td>
                    <td className="px-4 py-2.5 tabular-nums text-zinc-600">
                      {item.duplicates_removed}
                    </td>
                    <td className="px-4 py-2.5 text-[11px]">
                      {item.revalidated ? (
                        <span className="rounded bg-zinc-100 px-1.5 py-0.5 font-medium text-zinc-700">
                          Revalidated
                        </span>
                      ) : item.from_cache ? (
                        <span className="rounded bg-emerald-50 border border-emerald-200 px-1.5 py-0.5 font-medium text-emerald-700">
                          Cached
                        </span>
                      ) : (
                        <span className="rounded bg-zinc-100 px-1.5 py-0.5 text-zinc-600">
                          Fresh
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-2.5 text-[11px] text-zinc-500 whitespace-nowrap">
                      {new Date(item.created_at).toLocaleString()}
                    </td>
                    <td className="px-4 py-2.5 text-right whitespace-nowrap">
                      <div className="inline-flex items-center space-x-1.5">
                        <button
                          onClick={() => onLoadRun(item.id)}
                          className="inline-flex items-center space-x-1 rounded border border-zinc-200 bg-white px-2 py-1 text-[11px] font-medium text-zinc-700 hover:bg-zinc-50"
                        >
                          <span>Load</span>
                          <ArrowRight className="h-3 w-3" />
                        </button>
                        <button
                          onClick={() => onRevalidateRun(item)}
                          title="Re-scrape fresh data"
                          className="inline-flex items-center space-x-1 rounded border border-zinc-200 bg-white px-2 py-1 text-[11px] font-medium text-zinc-700 hover:bg-zinc-50"
                        >
                          <RefreshCw className="h-3 w-3" />
                          <span>Revalidate</span>
                        </button>
                        <button
                          onClick={() => onDeleteRun(item.id)}
                          aria-label="Delete history entry"
                          className="rounded p-1 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
