"use client";

import React, { useState } from "react";
import { X, Search, Building2, User, Check, ArrowRight, ShieldCheck, AlertCircle } from "lucide-react";
import { NPIRecord, searchNPI, importNPIRecord } from "../lib/api";

interface NPISearchModalProps {
  isOpen: boolean;
  onClose: () => void;
  onImportSuccess: () => void;
}

export const NPISearchModal: React.FC<NPISearchModalProps> = ({
  isOpen,
  onClose,
  onImportSuccess,
}) => {
  const [searchTerm, setSearchTerm] = useState("");
  const [npiNumber, setNpiNumber] = useState("");
  const [stateCode, setStateCode] = useState("");
  const [specialty, setSpecialty] = useState("");
  const [results, setResults] = useState<NPIRecord[]>([]);
  const [isSearching, setIsSearching] = useState(false);
  const [importingNPI, setImportingNPI] = useState<string | null>(null);
  const [importedNPIs, setImportedNPIs] = useState<string[]>([]);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  if (!isOpen) return null;

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsSearching(true);
    setErrorMessage(null);

    try {
      const res = await searchNPI({
        search_term: searchTerm || undefined,
        npi: npiNumber || undefined,
        state: stateCode.toUpperCase() || undefined,
        specialty: specialty || undefined,
        limit: 10,
      });
      setResults(res.results);
      if (res.results.length === 0) {
        setErrorMessage("No records returned from CMS NPI Registry for these criteria.");
      }
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to query CMS NPI Registry. Please try again."
      );
    } finally {
      setIsSearching(false);
    }
  };

  const handleImport = async (record: NPIRecord) => {
    setImportingNPI(record.npi);
    try {
      await importNPIRecord({
        npi: record.npi,
        auto_create_location: true,
        auto_create_practice: true,
      });
      setImportedNPIs((prev) => [...prev, record.npi]);
      onImportSuccess();
    } catch (err) {
      alert(err instanceof Error ? err.message : "Failed to import NPI record.");
    } finally {
      setImportingNPI(null);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-sm">
      <div className="relative w-full max-w-3xl max-h-[90vh] flex flex-col rounded-2xl bg-white shadow-2xl overflow-hidden">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4">
          <div className="flex items-center space-x-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-blue-50 text-blue-600">
              <Search className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-900">CMS NPPES NPI Registry Search</h2>
              <p className="text-xs text-slate-500">
                Official CMS Provider &amp; Organization Directory v2.1
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Search Inputs */}
        <form onSubmit={handleSearch} className="border-b border-slate-200 bg-slate-50/50 p-6">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
            <div className="sm:col-span-2">
              <label className="block text-xs font-semibold uppercase text-slate-500">
                Practice / Provider Name
              </label>
              <input
                type="text"
                placeholder="e.g. Columbia Valley Health"
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 shadow-sm focus:border-blue-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold uppercase text-slate-500">
                10-Digit NPI
              </label>
              <input
                type="text"
                placeholder="1098765432"
                maxLength={10}
                value={npiNumber}
                onChange={(e) => setNpiNumber(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 shadow-sm focus:border-blue-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold uppercase text-slate-500">State</label>
              <input
                type="text"
                placeholder="IL, CA, NY..."
                maxLength={2}
                value={stateCode}
                onChange={(e) => setStateCode(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm uppercase text-slate-800 shadow-sm focus:border-blue-500 focus:outline-none"
              />
            </div>
          </div>

          <div className="mt-4 flex items-center justify-between">
            <span className="text-xs text-slate-500">
              Cross-references live against existing clinical database with confidence scores.
            </span>
            <button
              type="submit"
              disabled={isSearching}
              className="inline-flex items-center space-x-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-blue-700 disabled:opacity-50"
            >
              {isSearching ? (
                <>
                  <div className="h-4 w-4 animate-spin rounded-full border-2 border-white border-t-transparent" />
                  <span>Searching CMS...</span>
                </>
              ) : (
                <>
                  <Search className="h-4 w-4" />
                  <span>Run Registry Search</span>
                </>
              )}
            </button>
          </div>
        </form>

        {/* Results Body */}
        <div className="flex-1 overflow-y-auto p-6 space-y-4">
          {errorMessage && (
            <div className="flex items-center space-x-2 rounded-lg bg-amber-50 p-4 text-xs text-amber-800">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{errorMessage}</span>
            </div>
          )}

          {results.length > 0 && (
            <div className="space-y-3">
              <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Found {results.length} Registry Records
              </p>
              {results.map((record) => {
                const isImported = importedNPIs.includes(record.npi);
                const isImporting = importingNPI === record.npi;

                return (
                  <div
                    key={record.npi}
                    className="flex flex-col sm:flex-row sm:items-center sm:justify-between rounded-xl border border-slate-200 bg-white p-4 shadow-sm hover:border-blue-300 transition"
                  >
                    <div className="space-y-1">
                      <div className="flex items-center space-x-2">
                        {record.entity_type === "organization" ? (
                          <span className="inline-flex items-center space-x-1 rounded bg-blue-50 px-2 py-0.5 text-xs font-semibold text-blue-700">
                            <Building2 className="h-3 w-3" />
                            <span>NPI-2 Organization</span>
                          </span>
                        ) : (
                          <span className="inline-flex items-center space-x-1 rounded bg-purple-50 px-2 py-0.5 text-xs font-semibold text-purple-700">
                            <User className="h-3 w-3" />
                            <span>NPI-1 Provider ({record.credential || "MD/DO"})</span>
                          </span>
                        )}
                        <span className="text-xs font-mono font-bold text-slate-600">
                          #{record.npi}
                        </span>
                        {record.match_confidence && (
                          <span className="inline-flex items-center text-xs font-medium text-emerald-600">
                            <ShieldCheck className="h-3.5 w-3.5 mr-0.5" />
                            {record.match_confidence}% Match
                          </span>
                        )}
                      </div>

                      <div className="text-sm font-bold text-slate-900">{record.name}</div>
                      <div className="text-xs text-slate-500">
                        {record.primary_specialty || "Clinical Practice"} &bull;{" "}
                        {record.city}, {record.state} {record.postal_code}
                      </div>
                    </div>

                    <div className="mt-3 sm:mt-0">
                      {isImported ? (
                        <span className="inline-flex items-center space-x-1 rounded-lg bg-emerald-50 px-3 py-1.5 text-xs font-semibold text-emerald-700 ring-1 ring-inset ring-emerald-600/20">
                          <Check className="h-3.5 w-3.5" />
                          <span>Imported</span>
                        </span>
                      ) : (
                        <button
                          onClick={() => handleImport(record)}
                          disabled={isImporting}
                          className="inline-flex items-center space-x-1 rounded-lg bg-blue-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-blue-700 disabled:opacity-50"
                        >
                          {isImporting ? (
                            <span>Importing...</span>
                          ) : (
                            <>
                              <span>Import Lead</span>
                              <ArrowRight className="h-3.5 w-3.5" />
                            </>
                          )}
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {results.length === 0 && !errorMessage && (
            <div className="flex flex-col items-center justify-center py-12 text-center text-slate-400">
              <Search className="h-10 w-10 text-slate-300 mb-2" />
              <p className="text-sm font-medium text-slate-600">
                Search the CMS NPI Registry by Name, NPI, or State
              </p>
              <p className="text-xs text-slate-400 max-w-sm mt-1">
                Enter a practice or provider name to cross-reference against all 7+ million registered US healthcare entities.
              </p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

