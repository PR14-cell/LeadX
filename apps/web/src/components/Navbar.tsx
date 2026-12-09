"use client";

import React from "react";
import { Activity, Download, Search, ShieldCheck } from "lucide-react";

interface NavbarProps {
  onOpenNPISearch: () => void;
  onExportExcel: () => void;
  isExporting: boolean;
}

export const Navbar: React.FC<NavbarProps> = ({
  onOpenNPISearch,
  onExportExcel,
  isExporting,
}) => {
  return (
    <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur-md">
      <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-3 sm:px-6 lg:px-8">
        <div className="flex items-center space-x-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-blue-600 text-white shadow-md shadow-blue-500/20">
            <Activity className="h-6 w-6" />
          </div>
          <div>
            <div className="flex items-center space-x-2">
              <span className="text-lg font-bold tracking-tight text-slate-900">
                Healthcare Lead Intelligence
              </span>
              <span className="inline-flex items-center rounded-full bg-blue-50 px-2 py-0.5 text-xs font-semibold text-blue-700 ring-1 ring-inset ring-blue-600/20">
                v1.0
              </span>
            </div>
            <p className="text-xs text-slate-500">
              CMS NPPES Registry &bull; AI Scoring &bull; EHR Signal Detection
            </p>
          </div>
        </div>

        <div className="flex items-center space-x-3">
          <button
            onClick={onOpenNPISearch}
            className="inline-flex items-center space-x-2 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 shadow-sm transition hover:bg-slate-50 focus:outline-none focus:ring-2 focus:ring-blue-500"
          >
            <Search className="h-4 w-4 text-slate-500" />
            <span>Search CMS NPI</span>
          </button>

          <button
            onClick={onExportExcel}
            disabled={isExporting}
            className="inline-flex items-center space-x-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white shadow-sm transition hover:bg-blue-700 focus:outline-none focus:ring-2 focus:ring-blue-500 disabled:opacity-50"
          >
            <Download className="h-4 w-4" />
            <span>{isExporting ? "Generating Excel..." : "Export Leads (.xlsx)"}</span>
          </button>
        </div>
      </div>
    </header>
  );
};

