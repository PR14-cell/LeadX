"use client";

import React, { useEffect, useState } from "react";
import { X, KeyRound, Copy, Check, Download } from "lucide-react";
import { fetchRecoveryCodesStatus, regenerateRecoveryCodes } from "../lib/api";

interface RecoveryCodesModalProps {
  isOpen: boolean;
  userEmail: string;
  onClose: () => void;
}

export const RecoveryCodesModal: React.FC<RecoveryCodesModalProps> = ({
  isOpen,
  userEmail,
  onClose,
}) => {
  const [remaining, setRemaining] = useState<number | null>(null);
  const [total, setTotal] = useState<number | null>(null);
  const [currentPassword, setCurrentPassword] = useState("");
  const [generatedCodes, setGeneratedCodes] = useState<string[] | null>(null);
  const [copied, setCopied] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!isOpen) {
      setCurrentPassword("");
      setGeneratedCodes(null);
      setCopied(false);
      setError(null);
      return;
    }
    fetchRecoveryCodesStatus()
      .then((res) => {
        setRemaining(res.remaining_count);
        setTotal(res.total_count);
      })
      .catch(() => {
        setRemaining(null);
        setTotal(null);
      });
  }, [isOpen]);

  if (!isOpen) return null;

  const handleRegenerate = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const res = await regenerateRecoveryCodes(currentPassword);
      setGeneratedCodes(res.recovery_codes);
      setRemaining(res.remaining_count);
      setTotal(res.recovery_codes.length);
      setCurrentPassword("");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not generate recovery codes.");
    } finally {
      setBusy(false);
    }
  };

  const handleCopy = () => {
    if (!generatedCodes) return;
    const text = generatedCodes.join("\n");
    if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(text).catch(() => {});
    } else if (typeof document !== "undefined") {
      const ta = document.createElement("textarea");
      ta.value = text;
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
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  const handleDownload = () => {
    if (!generatedCodes) return;
    const content = [
      "LeadX Account Recovery Codes",
      `Account: ${userEmail}`,
      `Generated: ${new Date().toISOString()}`,
      "",
      "Each code can be used ONCE to reset a forgotten password:",
      "",
      ...generatedCodes,
      "",
    ].join("\n");
    const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "leadx-recovery-codes.txt";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-zinc-900/40 p-4">
      <div className="w-full max-w-md rounded-lg border border-zinc-200 bg-white shadow-xl overflow-hidden">
        <div className="flex items-center justify-between border-b border-zinc-200 px-5 py-3.5">
          <div className="flex items-center space-x-2">
            <KeyRound className="h-4 w-4 text-zinc-600" />
            <div>
              <h2 className="text-sm font-semibold text-zinc-900">Recovery codes</h2>
              <p className="text-[11px] text-zinc-500">
                Single-use codes for resetting a forgotten password.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close recovery codes"
            className="rounded p-1 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="p-5 space-y-4 text-xs">
          <div className="rounded-md border border-zinc-200 bg-zinc-50 px-3 py-2 flex items-center justify-between">
            <span className="text-zinc-600">{userEmail}</span>
            <span className="font-medium text-zinc-900 tabular-nums">
              {remaining === null
                ? "—"
                : total === 0
                  ? "No codes generated yet"
                  : `${remaining} of ${total} unused`}
            </span>
          </div>

          {error && (
            <div className="rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-rose-800">
              {error}
            </div>
          )}

          {generatedCodes ? (
            <div className="space-y-3">
              <div className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-900">
                Save these now — they will not be shown again. Any previous codes have been replaced.
              </div>
              <div className="grid grid-cols-2 gap-2 rounded-md border border-zinc-200 bg-zinc-50 p-3 font-mono text-xs text-zinc-900">
                {generatedCodes.map((code) => (
                  <div
                    key={code}
                    className="rounded border border-zinc-200 bg-white px-2.5 py-1.5 text-center tracking-wider"
                  >
                    {code}
                  </div>
                ))}
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={handleCopy}
                  className="flex-1 inline-flex items-center justify-center space-x-1.5 rounded-md border border-zinc-200 bg-white px-3 py-1.5 font-medium text-zinc-700 hover:bg-zinc-50"
                >
                  {copied ? (
                    <>
                      <Check className="h-3.5 w-3.5 text-emerald-600" />
                      <span>Copied</span>
                    </>
                  ) : (
                    <>
                      <Copy className="h-3.5 w-3.5" />
                      <span>Copy all</span>
                    </>
                  )}
                </button>
                <button
                  type="button"
                  onClick={handleDownload}
                  className="flex-1 inline-flex items-center justify-center space-x-1.5 rounded-md border border-zinc-200 bg-white px-3 py-1.5 font-medium text-zinc-700 hover:bg-zinc-50"
                >
                  <Download className="h-3.5 w-3.5" />
                  <span>Download .txt</span>
                </button>
              </div>
            </div>
          ) : (
            <form onSubmit={handleRegenerate} className="space-y-3">
              <p className="text-[11px] text-zinc-500">
                Enter your current password to generate 8 fresh recovery codes. Existing unused
                codes will be invalidated.
              </p>
              <input
                type="password"
                required
                autoComplete="current-password"
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
                placeholder="Current password"
                className="w-full rounded-md border border-zinc-300 px-3 py-2 text-xs text-zinc-900 focus:border-zinc-900 focus:outline-none"
              />
              <button
                type="submit"
                disabled={busy || !currentPassword}
                className="w-full rounded-md bg-zinc-900 py-2 font-medium text-white hover:bg-zinc-800 disabled:opacity-50"
              >
                {busy ? "Generating..." : total === 0 ? "Generate recovery codes" : "Regenerate codes"}
              </button>
            </form>
          )}
        </div>
      </div>
    </div>
  );
};
