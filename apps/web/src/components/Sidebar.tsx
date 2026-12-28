"use client";

import React from "react";
import { Search, Table, History, Activity, Upload, Code2, KeyRound, LogOut, ShieldCheck } from "lucide-react";
import { AuthUser } from "../lib/api";

export type NavTab = "extractor" | "leads" | "history" | "intelligence" | "bulk" | "api";

interface SidebarProps {
  currentTab: NavTab;
  onSelectTab: (tab: NavTab) => void;
  totalLeadsCount: number;
  historyCount: number;
  cmsNpiActive: boolean;
  cmsNpiHealth?: "healthy" | "degraded" | "paused" | "unconfigured";
  cmsNpiCooldownSec?: number;
  cmsNpiHealthMessage?: string | null;
  googleMapsActive: boolean;
  aiBrainActive: boolean;
  onOpenConnections: () => void;
  currentUser?: AuthUser | null;
  canManageSecrets?: boolean;
  onOpenRecoveryCodes?: () => void;
  onSignOut?: () => void;
}

export const Sidebar: React.FC<SidebarProps> = ({
  currentTab,
  onSelectTab,
  totalLeadsCount,
  historyCount,
  cmsNpiActive,
  cmsNpiHealth,
  cmsNpiCooldownSec = 0,
  cmsNpiHealthMessage,
  googleMapsActive,
  aiBrainActive,
  onOpenConnections,
  currentUser,
  canManageSecrets = true,
  onOpenRecoveryCodes,
  onSignOut,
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
      id: "intelligence" as NavTab,
      label: "Intelligence",
      icon: <Activity className="h-4 w-4" />,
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
      <div className="p-3 border-t border-zinc-200 space-y-2">
        <button
          onClick={onOpenConnections}
          disabled={!canManageSecrets}
          title={canManageSecrets ? "Manage private API keys" : "Admin role required to edit API keys"}
          className="w-full rounded-md bg-white hover:bg-zinc-100/70 disabled:opacity-60 disabled:cursor-not-allowed p-2.5 border border-zinc-200 text-left text-xs transition"
        >
          <div className="flex items-center justify-between text-zinc-800 font-medium mb-2">
            <span className="flex items-center space-x-1.5">
              <KeyRound className="h-3.5 w-3.5 text-zinc-500" />
              <span>Data sources</span>
            </span>
            <span className="text-[11px] text-zinc-500">{canManageSecrets ? "Edit" : "Locked"}</span>
          </div>

          <div className="space-y-1 text-[11px] text-zinc-600">
            <div className="flex items-center justify-between gap-2">
              <span>NPPES</span>
              {!cmsNpiActive ? (
                <span className="text-zinc-400">Not set</span>
              ) : cmsNpiHealth === "paused" ? (
                <span
                  title={
                    cmsNpiHealthMessage ||
                    `CMS NPPES requests paused (${Math.ceil(cmsNpiCooldownSec)}s cooldown)`
                  }
                  className="text-rose-700 font-medium"
                >
                  {cmsNpiCooldownSec > 0
                    ? `Paused (${Math.ceil(cmsNpiCooldownSec)}s)`
                    : "Paused"}
                </span>
              ) : cmsNpiHealth === "degraded" ? (
                <span
                  title={cmsNpiHealthMessage || "Recent CMS NPPES request errors"}
                  className="text-amber-700 font-medium"
                >
                  Degraded
                </span>
              ) : (
                <span className="text-emerald-700 font-medium">Ready</span>
              )}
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

        {currentUser && (
          <div className="flex items-center justify-between rounded-md border border-zinc-200 bg-white px-2.5 py-2 text-[11px]">
            <div className="min-w-0">
              <div className="truncate font-medium text-zinc-800">{currentUser.email}</div>
              <div className="truncate text-[10px] text-zinc-400 uppercase tracking-wide">
                {currentUser.roles[0] || "user"}
              </div>
            </div>
            <div className="flex items-center shrink-0 ml-1">
              {onOpenRecoveryCodes && (
                <button
                  type="button"
                  onClick={onOpenRecoveryCodes}
                  title="Manage password recovery codes"
                  aria-label="Manage password recovery codes"
                  className="rounded p-1 text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900"
                >
                  <ShieldCheck className="h-3.5 w-3.5" />
                </button>
              )}
              {onSignOut && (
                <button
                  type="button"
                  onClick={onSignOut}
                  title="Sign out"
                  aria-label="Sign out"
                  className="rounded p-1 text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900"
                >
                  <LogOut className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          </div>
        )}
      </div>
    </aside>
  );
};
