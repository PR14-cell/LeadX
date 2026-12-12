"use client";

import React, { useState } from "react";
import { X, Sparkles, Check, Zap, ArrowRight, ShieldCheck } from "lucide-react";
import { Practice, LeadScoreBreakdown, calculatePracticeScore } from "../lib/api";

interface ScoreCalculationModalProps {
  practice: Practice | null;
  isOpen: boolean;
  onClose: () => void;
  onScoreSuccess: (updated: Practice) => void;
}

export const ScoreCalculationModal: React.FC<ScoreCalculationModalProps> = ({
  practice,
  isOpen,
  onClose,
  onScoreSuccess,
}) => {
  const [isCalculating, setIsCalculating] = useState(false);
  const [result, setResult] = useState<LeadScoreBreakdown | null>(null);

  if (!isOpen || !practice) return null;

  const handleRunScore = async () => {
    setIsCalculating(true);
    try {
      const breakdown = await calculatePracticeScore(practice.id);
      setResult(breakdown);
      onScoreSuccess({
        ...practice,
        lead_score: breakdown.total_score,
        tier: breakdown.tier,
      });
    } catch {
      alert("Failed to compute score.");
    } finally {
      setIsCalculating(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-sm">
      <div className="w-full max-w-lg rounded-2xl bg-white shadow-2xl overflow-hidden">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4">
          <div className="flex items-center space-x-2">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-50 text-indigo-600">
              <Sparkles className="h-4 w-4" />
            </div>
            <h3 className="font-bold text-slate-900">AI Lead Scoring Engine</h3>
          </div>
          <button onClick={onClose} className="rounded p-1 text-slate-400 hover:text-slate-600">
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Content */}
        <div className="p-6 space-y-5">
          <div>
            <h4 className="text-base font-bold text-slate-900">{practice.name}</h4>
            <p className="text-xs text-slate-500">
              Computes an explainable 4-pillar qualification score (0-100) combining provider scale, EHR signals, reachability metrics, and CMS NPPES verification.
            </p>
          </div>

          {!result ? (
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-3 text-xs text-slate-600">
              <div className="flex items-center justify-between font-medium">
                <span>1. Clinical Scale &amp; Provider Density</span>
                <span className="text-slate-400">Max 30 pts</span>
              </div>
              <div className="flex items-center justify-between font-medium">
                <span>2. Technology Stack &amp; EHR Infrastructure</span>
                <span className="text-slate-400">Max 25 pts</span>
              </div>
              <div className="flex items-center justify-between font-medium">
                <span>3. Contact Reachability &amp; Key Personnel</span>
                <span className="text-slate-400">Max 25 pts</span>
              </div>
              <div className="flex items-center justify-between font-medium">
                <span>4. NPPES Registry &amp; NPI Verification</span>
                <span className="text-slate-400">Max 20 pts</span>
              </div>
            </div>
          ) : (
            <div className="rounded-xl border border-indigo-100 bg-indigo-50/40 p-4 space-y-4">
              <div className="flex items-baseline justify-between">
                <div>
                  <span className="text-xs font-bold uppercase tracking-wider text-indigo-600">
                    Calculated Lead Score
                  </span>
                  <div className="flex items-baseline space-x-1.5 mt-0.5">
                    <span className="text-3xl font-extrabold text-slate-900">{result.total_score}</span>
                    <span className="text-xs font-semibold text-slate-400">/ 100</span>
                  </div>
                </div>
                <span className="rounded-lg bg-indigo-600 px-3 py-1 text-xs font-bold text-white shadow-sm">
                  {result.tier.replace(/_/g, " ")}
                </span>
              </div>

              <div className="space-y-2 text-xs border-t border-indigo-100 pt-3">
                <div className="flex justify-between">
                  <span className="text-slate-600 font-medium">Scale (Providers &amp; Sites):</span>
                  <span className="font-bold text-slate-900">{result.scale_score} / 30</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-600 font-medium">Tech Stack (EHR &amp; Portals):</span>
                  <span className="font-bold text-slate-900">{result.tech_score} / 25</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-600 font-medium">Reachability (Phones &amp; Email):</span>
                  <span className="font-bold text-slate-900">{result.reachability_score} / 25</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-600 font-medium">Verification (NPI Cross-Ref):</span>
                  <span className="font-bold text-slate-900">{result.verification_score} / 100</span>
                </div>
              </div>
            </div>
          )}

          {/* Action Button */}
          <div className="flex justify-end space-x-2 pt-2">
            <button
              onClick={onClose}
              className="rounded-lg border border-slate-300 px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              {result ? "Done" : "Cancel"}
            </button>
            {!result ? (
              <button
                onClick={handleRunScore}
                disabled={isCalculating}
                className="inline-flex items-center space-x-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow hover:bg-indigo-700 disabled:opacity-50"
              >
                {isCalculating ? (
                  <>
                    <div className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-white border-t-transparent" />
                    <span>Evaluating Pillars...</span>
                  </>
                ) : (
                  <>
                    <Sparkles className="h-3.5 w-3.5" />
                    <span>Calculate Score</span>
                  </>
                )}
              </button>
            ) : null}
          </div>
        </div>
      </div>
    </div>
  );
};

