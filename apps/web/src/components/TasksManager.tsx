"use client";

import React from "react";
import {
  FileSpreadsheet,
  Download,
  CheckCircle2,
  Clock,
  ArrowRight,
  Database,
  FileText,
  Trash2,
} from "lucide-react";
import { ExtractionTask, Practice, downloadExcelReport, FALLBACK_PRACTICES } from "../lib/api";

interface TasksManagerProps {
  tasks: ExtractionTask[];
  practices?: Practice[];
  onViewGrid: () => void;
  onNewScrape: () => void;
}

export const TasksManager: React.FC<TasksManagerProps> = ({
  tasks,
  practices,
  onViewGrid,
  onNewScrape,
}) => {
  return (
    <div className="space-y-6 max-w-5xl">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">
            Tasks &amp; Extraction History
          </h1>
          <p className="text-xs text-slate-500 mt-1">
            Review past scraping jobs, execution runtimes, and download ready Excel &amp; CSV datasets.
          </p>
        </div>

        <button
          onClick={onNewScrape}
          className="inline-flex items-center space-x-1.5 rounded-xl bg-blue-600 px-4 py-2 text-xs font-bold text-white shadow-sm hover:bg-blue-700 transition"
        >
          <span>+ New Extraction</span>
        </button>
      </div>

      <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
          <thead className="bg-slate-50 font-semibold uppercase tracking-wider text-slate-500">
            <tr>
              <th scope="col" className="px-6 py-3.5">
                Task Name / Parameters
              </th>
              <th scope="col" className="px-6 py-3.5">
                Status
              </th>
              <th scope="col" className="px-6 py-3.5">
                Records Extracted
              </th>
              <th scope="col" className="px-6 py-3.5">
                Runtime
              </th>
              <th scope="col" className="px-6 py-3.5">
                Enrichments
              </th>
              <th scope="col" className="px-6 py-3.5 text-right">
                Actions
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 bg-white">
            {tasks.map((task) => (
              <tr key={task.id} className="hover:bg-slate-50/80 transition">
                <td className="px-6 py-4">
                  <div className="font-bold text-slate-900">{task.name}</div>
                  <div className="text-[11px] text-slate-400 mt-0.5">
                    ID: {task.id} &bull; {new Date(task.created_at).toLocaleDateString()}
                  </div>
                </td>

                <td className="px-6 py-4">
                  <span className="inline-flex items-center space-x-1 rounded-full bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-700 ring-1 ring-inset ring-emerald-600/20">
                    <CheckCircle2 className="h-3 w-3" />
                    <span>Completed</span>
                  </span>
                </td>

                <td className="px-6 py-4 font-bold text-slate-800">
                  {task.records_extracted} leads
                </td>

                <td className="px-6 py-4 text-slate-500">
                  {task.duration_sec}s
                </td>

                <td className="px-6 py-4">
                  <div className="flex flex-wrap gap-1">
                    {task.enrichments.map((e, idx) => (
                      <span
                        key={idx}
                        className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-600"
                      >
                        {e}
                      </span>
                    ))}
                  </div>
                </td>

                <td className="px-6 py-4 text-right">
                  <div className="flex items-center justify-end space-x-2">
                    <button
                      onClick={() =>
                        downloadExcelReport(practices && practices.length > 0 ? practices : FALLBACK_PRACTICES)
                      }
                      title="Download Excel Workbook"
                      className="inline-flex items-center space-x-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 shadow-sm hover:bg-slate-50 hover:text-blue-600"
                    >
                      <Download className="h-3.5 w-3.5" />
                      <span>XLSX</span>
                    </button>

                    <button
                      onClick={onViewGrid}
                      className="inline-flex items-center space-x-1 rounded-lg bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-800 hover:bg-slate-200"
                    >
                      <span>View</span>
                      <ArrowRight className="h-3 w-3" />
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
};

