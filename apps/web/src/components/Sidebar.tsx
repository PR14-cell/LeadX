"use client";

import React from "react";
import { Search, Table, History, Upload, Code2, KeyRound } from "lucide-react";

export type NavTab = "extractor" | "leads" | "history" | "bulk" | "api";

interface SidebarProps {
  currentTab: NavTab;
  onSelectTab: (tab: NavTab) => void;
  totalLeadsCount: number;
  historyCount: number;
  cmsNpiActive: boolean;
  googleMapsActive: boolean;
  aiBrainActive: boolean;
  onOpenConnections: () => void;
}

export const Sidebar: React.FC<SidebarProps> = ({
  currentTab,
  onSelectTab,
  totalLeadsCount,
  historyCount,
  cmsNpiActive,
  googleMapsActive,
  aiBrainActive,
  onOpenConnections,
}) => {
  const navItems = [
    {
      id: "extractor" as NavTab,
      label: "Search",
      icon: <Search className="h-4 w-4" />,
    },
    {
      id: "leads" as NavTab,
      label: "Saved leads",
      count: totalLeadsCount,
      icon: <Table className="h-4 w-4" />,
    },
    {
      id: "history" as NavTab,
      label: "History",
      count: historyCount,
      icon: <History className="h-4 w-4" />,
    },
    {
      id: "bulk" as NavTab,
      label: "Bulk NPI lookup",
      icon: <Upload className="h-4 w-4" />,
    },
    {
      id: "api" as NavTab,
      label: "API",
      icon: <Code2 className="h-4 w-4" />,
    },
  ];

  return (
    <aside className="w-48 shrink-0 border-r border-zinc-200 bg-zinc-50/70 flex flex-col min-h-screen">
      {/* Wordmark */}
      <div className="h-12 px-4 border-b border-zinc-200 flex items-center justify-between">
        <span className="font-semibold text-zinc-900 text-sm tracking-tight">LeadX</span>
      </div>

      {/* Navigation */}
      <nav className="flex-1 p-2.5 space-y-0.5">
        {navItems.map((item) => {
          const isActive = currentTab === item.id;
          return (
            <button
              key={item.id}
              onClick={() => onSelectTab(item.id)}
              className={`w-full flex items-center justify-between rounded-md px-2.5 py-2 text-[13px] font-medium transition-colors ${
                isActive
                  ? "bg-zinc-200/70 text-zinc-900"
                  : "text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900"
              }`}
            >
              <span className="flex items-center space-x-2.5">
                <span className={isActive ? "text-zinc-900" : "text-zinc-400"}>{item.icon}</span>
                <span>{item.label}</span>
              </span>
              {typeof item.count === "number" && (
                <span className="text-[11px] tabular-nums text-zinc-500">{item.count}</span>
              )}
            </button>
          );
        })}
      </nav>

      {/* API Status Box */}
      <div className="p-3 border-t border-zinc-200">
        <button
          onClick={onOpenConnections}
          className="w-full rounded-md bg-white hover:bg-zinc-100/70 p-2.5 border border-zinc-200 text-left text-xs transition"
        >
          <div className="flex items-center justify-between text-zinc-800 font-medium mb-2">
            <span className="flex items-center space-x-1.5">
              <KeyRound className="h-3.5 w-3.5 text-zinc-500" />
              <span>Data sources</span>
            </span>
            <span className="text-[11px] text-zinc-500">Edit</span>
          </div>

          <div className="space-y-1 text-[11px] text-zinc-600">
            <div className="flex items-center justify-between">
              <span>NPPES</span>
              <span className={cmsNpiActive ? "text-emerald-700 font-medium" : "text-zinc-400"}>
                {cmsNpiActive ? "Ready" : "Not set"}
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span>Google Maps</span>
              <span className={googleMapsActive ? "text-emerald-700 font-medium" : "text-zinc-400"}>
                {googleMapsActive ? "Ready" : "No key"}
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span>AI model</span>
              <span className={aiBrainActive ? "text-emerald-700 font-medium" : "text-zinc-500"}>
                {aiBrainActive ? "Connected" : "Rules"}
              </span>
            </div>
          </div>
        </button>
      </div>
    </aside>
  );
};
