"use client";

import React, { useState } from "react";
import {
  Clock,
  Play,
  Plus,
  CheckCircle2,
  Bell,
  Send,
  Webhook,
  Calendar,
  Layers,
  X,
} from "lucide-react";
import { ScheduledScraper, INITIAL_AUTOMATIONS } from "../lib/api";

interface AutomationsViewProps {
  onTriggerRun: (name: string) => void;
}

export const AutomationsView: React.FC<AutomationsViewProps> = ({ onTriggerRun }) => {
  const [schedules, setSchedules] = useState<ScheduledScraper[]>(INITIAL_AUTOMATIONS);
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [name, setName] = useState("");
  const [category, setCategory] = useState("Cardiology");
  const [state, setState] = useState("CA");
  const [frequency, setFrequency] = useState<"daily" | "weekly" | "monthly">("weekly");
  const [destination, setDestination] = useState<"webhook" | "email" | "database">("webhook");
  const [webhookUrl, setWebhookUrl] = useState("https://hooks.zapier.com/hooks/catch/sample");

  const toggleActive = (id: string) => {
    setSchedules((prev) =>
      prev.map((s) => (s.id === id ? { ...s, is_active: !s.is_active } : s))
    );
  };

  const handleCreate = (e: React.FormEvent) => {
    e.preventDefault();
    const newSchedule: ScheduledScraper = {
      id: `sched_${Date.now().toString(36)}`,
      name: name || `${category} Monitor (${state})`,
      category,
      state,
      frequency,
      destination,
      webhook_url: destination === "webhook" ? webhookUrl : undefined,
      is_active: true,
      next_run: frequency === "daily" ? "Tomorrow at 08:00 AM" : "Next Monday at 08:00 AM",
      leads_collected: 0,
    };
    setSchedules((prev) => [newSchedule, ...prev]);
    setIsModalOpen(false);
    setName("");
  };

  return (
    <div className="space-y-6 max-w-5xl">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <div className="flex items-center space-x-2 text-xs font-semibold text-blue-600 uppercase tracking-wider">
            <Clock className="h-3.5 w-3.5" />
            <span>LeadX Recurring Webhooks</span>
          </div>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
            Schedules &amp; Background Automations
          </h1>
          <p className="mt-1 text-xs text-slate-500">
            Set automated monitors to continuously crawl newly registered CMS providers and technology changes, then push straight to your webhook or CRM.
          </p>
        </div>

        <button
          onClick={() => setIsModalOpen(true)}
          className="inline-flex items-center space-x-1.5 rounded-xl bg-blue-600 px-4 py-2 text-xs font-bold text-white shadow-sm hover:bg-blue-700 transition"
        >
          <Plus className="h-3.5 w-3.5" />
          <span>New Scheduled Monitor</span>
        </button>
      </div>

      {/* Grid of Schedules */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {schedules.map((item) => (
          <div
            key={item.id}
            className={`rounded-2xl border p-5 transition flex flex-col justify-between ${item.is_active
                ? "border-slate-200 bg-white shadow-sm"
                : "border-slate-200/60 bg-slate-50/50 opacity-75"
              }`}
          >
            <div>
              <div className="flex items-start justify-between">
                <span className="rounded bg-blue-50 px-2 py-0.5 text-[10px] font-bold text-blue-700 uppercase">
                  {item.frequency}
                </span>

                <button
                  onClick={() => toggleActive(item.id)}
                  className={`rounded-full px-2 py-0.5 text-[10px] font-bold transition ${item.is_active
                      ? "bg-emerald-100 text-emerald-800"
                      : "bg-slate-200 text-slate-600"
                    }`}
                >
                  {item.is_active ? "Active" : "Paused"}
                </button>
              </div>

              <h3 className="mt-3 font-bold text-slate-900 text-sm leading-snug">{item.name}</h3>
              <p className="text-xs text-slate-500 mt-0.5">
                Target: {item.category} &bull; {item.state}
              </p>

              <div className="mt-4 space-y-1.5 text-xs text-slate-600 border-t border-slate-100 pt-3">
                <div className="flex justify-between">
                  <span className="text-slate-400">Destination:</span>
                  <span className="font-semibold text-slate-800 uppercase text-[11px]">
                    {item.destination}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-400">Next Execution:</span>
                  <span className="text-slate-700 font-medium">{item.next_run}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-400">Total Leads Ingested:</span>
                  <span className="font-bold text-blue-600">{item.leads_collected}</span>
                </div>
              </div>
            </div>

            <div className="mt-5 pt-3 border-t border-slate-100 flex items-center justify-between">
              <span className="text-[10px] text-slate-400">ID: {item.id}</span>
              <button
                onClick={() => onTriggerRun(item.name)}
                className="inline-flex items-center space-x-1 rounded-lg bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-800 hover:bg-slate-200 transition"
              >
                <Play className="h-3 w-3 text-slate-600" />
                <span>Run Now</span>
              </button>
            </div>
          </div>
        ))}
      </div>

      {/* New Schedule Modal */}
      {isModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-sm">
          <form
            onSubmit={handleCreate}
            className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl space-y-4"
          >
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="font-bold text-slate-900 text-sm">Create Scheduled Extraction</h3>
              <button
                type="button"
                onClick={() => setIsModalOpen(false)}
                className="rounded p-1 text-slate-400 hover:text-slate-600"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">
                Monitor Title
              </label>
              <input
                type="text"
                placeholder="e.g. Weekly California Cardiology Sync"
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="w-full rounded-xl border border-slate-200 p-2 text-xs focus:border-blue-500 focus:outline-none"
              />
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-semibold text-slate-600 mb-1">
                  Specialty
                </label>
                <select
                  value={category}
                  onChange={(e) => setCategory(e.target.value)}
                  className="w-full rounded-xl border border-slate-200 p-2 text-xs focus:border-blue-500 focus:outline-none"
                >
                  <option value="Cardiology">Cardiology</option>
                  <option value="Primary Care">Primary Care</option>
                  <option value="Orthopedics">Orthopedics</option>
                  <option value="Dermatology">Dermatology</option>
                  <option value="Pediatrics">Pediatrics</option>
                </select>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-600 mb-1">
                  Jurisdiction
                </label>
                <select
                  value={state}
                  onChange={(e) => setState(e.target.value)}
                  className="w-full rounded-xl border border-slate-200 p-2 text-xs focus:border-blue-500 focus:outline-none"
                >
                  <option value="CA">California (CA)</option>
                  <option value="IL">Illinois (IL)</option>
                  <option value="NY">New York (NY)</option>
                  <option value="TX">Texas (TX)</option>
                  <option value="FL">Florida (FL)</option>
                </select>
              </div>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-semibold text-slate-600 mb-1">
                  Frequency
                </label>
                <select
                  value={frequency}
                  onChange={(e) => setFrequency(e.target.value as any)}
                  className="w-full rounded-xl border border-slate-200 p-2 text-xs focus:border-blue-500 focus:outline-none"
                >
                  <option value="daily">Daily</option>
                  <option value="weekly">Weekly</option>
                  <option value="monthly">Monthly</option>
                </select>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-600 mb-1">
                  Destination
                </label>
                <select
                  value={destination}
                  onChange={(e) => setDestination(e.target.value as any)}
                  className="w-full rounded-xl border border-slate-200 p-2 text-xs focus:border-blue-500 focus:outline-none"
                >
                  <option value="webhook">Webhook URL</option>
                  <option value="database">Save to Database</option>
                  <option value="email">Email Digest</option>
                </select>
              </div>
            </div>

            {destination === "webhook" && (
              <div>
                <label className="block text-xs font-semibold text-slate-600 mb-1">
                  Webhook URL
                </label>
                <input
                  type="url"
                  value={webhookUrl}
                  onChange={(e) => setWebhookUrl(e.target.value)}
                  className="w-full rounded-xl border border-slate-200 p-2 text-xs font-mono focus:border-blue-500 focus:outline-none"
                />
              </div>
            )}

            <div className="flex justify-end space-x-2 pt-2 border-t border-slate-100">
              <button
                type="button"
                onClick={() => setIsModalOpen(false)}
                className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-50"
              >
                Cancel
              </button>
              <button
                type="submit"
                className="rounded-lg bg-blue-600 px-4 py-1.5 text-xs font-bold text-white hover:bg-blue-700"
              >
                Save Schedule
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
};

