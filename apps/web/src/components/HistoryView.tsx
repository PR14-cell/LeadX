"use client";

import React, { useMemo, useState } from "react";
import { RefreshCw, Trash2, ArrowRight, Search, Info } from "lucide-react";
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

const PAGE_SIZE = 10;

function formatCategories(raw: string): string {
  return raw
    .split(",")
    .map((part) => part.trim())
    .filter(Boolean)
    .join(", ");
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
  const [searchTerm, setSearchTerm] = useState("");
  const [sourceFilter, setSourceFilter] = useState<"all" | "cached" | "fresh" | "revalidated">(
    "all"
  );
  const [page, setPage] = useState(1);

  const filtered = useMemo(() => {
    const q = searchTerm.trim().toLowerCase();
    return items.filter((item) => {
      if (sourceFilter === "cached" && (!item.from_cache || item.revalidated)) return false;
      if (sourceFilter === "revalidated" && !item.revalidated) return false;
      if (sourceFilter === "fresh" && (item.from_cache || item.revalidated)) return false;
      if (!q) return true;
      const haystack = [
        item.query_summary,
        item.category,
        item.city,
        item.state,
        item.country,
        item.postal_code,
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return haystack.includes(q);
    });
  }, [items, searchTerm, sourceFilter]);

  const totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const safePage = Math.min(page, totalPages);
  const pageItems = filtered.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE);

  return (
    <div className="space-y-4 max-w-5xl">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-zinc-900">Search history</h1>
          <p className="text-xs text-zinc-500 mt-0.5">
            Cached queries load instantly without re-scraping. Revalidate when you want fresh data.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {onWarmCache && items.length > 0 && (
            <button
              onClick={onWarmCache}
              disabled={warmingCache}
              title="Slowly re-scrapes your 3 most recent unique queries sequentially (1+ second pacing between requests) to refresh the cache without triggering API or website rate limits."
              className="inline-flex items-center space-x-1.5 rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-50"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 text-zinc-500 ${warmingCache ? "animate-spin" : ""}`}
              />
              <span>{warmingCache ? "Warming cache..." : "Warm cache (slow)"}</span>
              <Info className="h-3 w-3 text-zinc-400" />
            </button>
          )}
          <button
            onClick={onRefreshList}
            disabled={refreshing}
            className="inline-flex items-center space-x-1.5 rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-50"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 text-zinc-500 ${refreshing ? "animate-spin" : ""}`}
            />
            <span>{refreshing ? "Refreshing..." : "Refresh"}</span>
          </button>
        </div>
      </div>

      {/* Filter & Search Bar */}
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-[220px] flex-1">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-400" />
          <input
            type="text"
            value={searchTerm}
            onChange={(e) => {
              setSearchTerm(e.target.value);
              setPage(1);
            }}
            placeholder="Search history by specialty, city, state, or ZIP..."
            className="w-full rounded-md border border-zinc-200 bg-white py-1.5 pl-8 pr-3 text-xs text-zinc-900 placeholder-zinc-400 focus:border-zinc-900 focus:outline-none"
          />
        </div>
        <select
          value={sourceFilter}
          onChange={(e) => {
            setSourceFilter(e.target.value as any);
            setPage(1);
          }}
          aria-label="Filter history by source"
          className="rounded-md border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 focus:border-zinc-900 focus:outline-none"
        >
          <option value="all">All runs</option>
          <option value="cached">Cached</option>
          <option value="fresh">Fresh</option>
          <option value="revalidated">Revalidated</option>
        </select>
        <span className="text-[11px] text-zinc-500 tabular-nums">
          {filtered.length} run(s)
        </span>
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
              {pageItems.length === 0 ? (
                <tr>
                  <td colSpan={8} className="py-12 text-center text-zinc-400">
                    {items.length === 0
                      ? "No search history yet. Run a search to cache results here."
                      : "No history runs match your current filter."}
                  </td>
                </tr>
              ) : (
                pageItems.map((item) => (
                  <tr key={item.id} className="hover:bg-zinc-50/80">
                    <td className="px-4 py-2.5">
                      <div className="font-medium text-zinc-900">
                        {formatCategories(item.query_summary)}
                      </div>
                      <div className="text-[11px] text-zinc-400">
                        {formatCategories(item.category)} &middot; {item.office_size}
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

        {totalPages > 1 && (
          <div className="flex items-center justify-between border-t border-zinc-200 bg-zinc-50 px-4 py-2 text-xs text-zinc-600">
            <span className="tabular-nums">
              Page {safePage} of {totalPages}
            </span>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                disabled={safePage <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="rounded border border-zinc-200 bg-white px-2.5 py-1 text-[11px] font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-40"
              >
                Previous
              </button>
              <button
                type="button"
                disabled={safePage >= totalPages}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                className="rounded border border-zinc-200 bg-white px-2.5 py-1 text-[11px] font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-40"
              >
                Next
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
