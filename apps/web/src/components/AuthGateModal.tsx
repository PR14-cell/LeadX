"use client";

import React, { useState } from "react";
import { Lock, ShieldCheck, Copy, Check, Download, KeyRound } from "lucide-react";
import {
  AuthUser,
  bootstrapAdmin,
  loginUser,
  resetPasswordWithRecoveryCode,
} from "../lib/api";

interface AuthGateModalProps {
  initialized: boolean;
  standaloneMode: boolean;
  onAuthenticated: (user: AuthUser) => void;
}

function downloadCodesFile(email: string, codes: string[]) {
  const content = [
    "LeadX Account Recovery Codes",
    `Account: ${email}`,
    `Generated: ${new Date().toISOString()}`,
    "",
    "Each code can be used ONCE to reset a forgotten password:",
    "",
    ...codes,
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
}

function copyTextFallback(text: string) {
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
}

export const AuthGateModal: React.FC<AuthGateModalProps> = ({
  initialized,
  standaloneMode,
  onAuthenticated,
}) => {
  const [view, setView] = useState<"auth" | "forgot" | "show_codes">("auth");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [recoveryCode, setRecoveryCode] = useState("");
  const [pendingUser, setPendingUser] = useState<AuthUser | null>(null);
  const [issuedCodes, setIssuedCodes] = useState<string[]>([]);
  const [copiedCodes, setCopiedCodes] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const handleAuthSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setNotice(null);
    if (!initialized && password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }
    setSubmitting(true);
    try {
      if (initialized) {
        const user = await loginUser(email.trim(), password);
        setPassword("");
        onAuthenticated(user);
      } else {
        const res = await bootstrapAdmin(email.trim(), password);
        setPassword("");
        setConfirmPassword("");
        if (res.recovery_codes.length > 0) {
          setPendingUser(res.user);
          setIssuedCodes(res.recovery_codes);
          setView("show_codes");
        } else {
          onAuthenticated(res.user);
        }
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleForgotSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setNotice(null);
    if (password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }
    setSubmitting(true);
    try {
      const res = await resetPasswordWithRecoveryCode({
        email: email.trim(),
        recovery_code: recoveryCode.trim(),
        new_password: password,
      });
      setRecoveryCode("");
      setPassword("");
      setConfirmPassword("");
      setNotice(res.message);
      setView("auth");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Password reset failed.");
    } finally {
      setSubmitting(false);
    }
  };

  if (view === "show_codes" && pendingUser) {
    return (
      <div className="fixed inset-0 z-50 flex items-center justify-center bg-zinc-950/50 backdrop-blur-sm p-4">
        <div className="w-full max-w-md rounded-xl border border-zinc-200 bg-white shadow-xl overflow-hidden">
          <div className="border-b border-zinc-100 bg-zinc-50 px-6 py-4 flex items-center space-x-2.5">
            <KeyRound className="h-4 w-4 text-emerald-700" />
            <div>
              <h2 className="text-sm font-semibold text-zinc-900">Save your recovery codes</h2>
              <p className="text-[11px] text-zinc-500">
                Shown once. Each single-use code lets you reset a forgotten password.
              </p>
            </div>
          </div>

          <div className="p-6 space-y-4">
            <div className="grid grid-cols-2 gap-2 rounded-md border border-zinc-200 bg-zinc-50 p-3 font-mono text-xs text-zinc-900">
              {issuedCodes.map((code) => (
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
                onClick={() => {
                  copyTextFallback(issuedCodes.join("\n"));
                  setCopiedCodes(true);
                  setTimeout(() => setCopiedCodes(false), 1800);
                }}
                className="flex-1 inline-flex items-center justify-center space-x-1.5 rounded-md border border-zinc-200 bg-white px-3 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50"
              >
                {copiedCodes ? (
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
                onClick={() => downloadCodesFile(pendingUser.email, issuedCodes)}
                className="flex-1 inline-flex items-center justify-center space-x-1.5 rounded-md border border-zinc-200 bg-white px-3 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50"
              >
                <Download className="h-3.5 w-3.5" />
                <span>Download .txt</span>
              </button>
            </div>

            <button
              type="button"
              onClick={() => {
                const u = pendingUser;
                setIssuedCodes([]);
                setPendingUser(null);
                onAuthenticated(u);
              }}
              className="w-full rounded-md bg-zinc-900 py-2 text-xs font-medium text-white hover:bg-zinc-800"
            >
              I saved my codes — Continue
            </button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-zinc-950/50 backdrop-blur-sm p-4">
      <div className="w-full max-w-md rounded-xl border border-zinc-200 bg-white shadow-xl overflow-hidden">
        <div className="border-b border-zinc-100 bg-zinc-50 px-6 py-4 flex items-center space-x-2.5">
          {view === "forgot" ? (
            <KeyRound className="h-4 w-4 text-zinc-700" />
          ) : initialized ? (
            <Lock className="h-4 w-4 text-zinc-700" />
          ) : (
            <ShieldCheck className="h-4 w-4 text-emerald-700" />
          )}
          <div>
            <h2 className="text-sm font-semibold text-zinc-900">
              {view === "forgot"
                ? "Reset forgotten password"
                : initialized
                  ? "Sign in to LeadX"
                  : "Create LeadX Administrator"}
            </h2>
            <p className="text-[11px] text-zinc-500">
              {view === "forgot"
                ? "Use one of your single-use recovery codes to set a new password."
                : initialized
                  ? "JWT authentication and RBAC protect saved leads, searches, and API secrets."
                  : standaloneMode
                    ? "First-run standalone setup. Creates your local admin account."
                    : "One-time setup to create the initial administrator account."}
            </p>
          </div>
        </div>

        {view === "forgot" ? (
          <form onSubmit={handleForgotSubmit} className="p-6 space-y-4">
            {error && (
              <div className="rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
                {error}
              </div>
            )}

            <div>
              <label className="block text-xs font-medium text-zinc-700 mb-1">Email</label>
              <input
                type="email"
                required
                autoComplete="username"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="admin@clinic.org"
                className="w-full rounded-md border border-zinc-300 px-3 py-2 text-xs text-zinc-900 focus:border-zinc-900 focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-zinc-700 mb-1">Recovery code</label>
              <input
                type="text"
                required
                autoComplete="one-time-code"
                value={recoveryCode}
                onChange={(e) => setRecoveryCode(e.target.value)}
                placeholder="XXXX-XXXX-XXXX"
                className="w-full rounded-md border border-zinc-300 px-3 py-2 font-mono text-xs text-zinc-900 tracking-wider uppercase focus:border-zinc-900 focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-zinc-700 mb-1">
                New password (min 8 chars)
              </label>
              <input
                type="password"
                required
                minLength={8}
                autoComplete="new-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="w-full rounded-md border border-zinc-300 px-3 py-2 text-xs text-zinc-900 focus:border-zinc-900 focus:outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-zinc-700 mb-1">
                Confirm new password
              </label>
              <input
                type="password"
                required
                minLength={8}
                autoComplete="new-password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                className="w-full rounded-md border border-zinc-300 px-3 py-2 text-xs text-zinc-900 focus:border-zinc-900 focus:outline-none"
              />
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded-md bg-zinc-900 py-2 text-xs font-medium text-white hover:bg-zinc-800 disabled:opacity-50"
            >
              {submitting ? "Resetting password..." : "Reset password"}
            </button>

            <div className="flex items-center justify-between text-[11px] pt-1">
              <button
                type="button"
                onClick={() => {
                  setError(null);
                  setPassword("");
                  setConfirmPassword("");
                  setRecoveryCode("");
                  setView("auth");
                }}
                className="text-zinc-600 hover:text-zinc-900 underline decoration-zinc-300"
              >
                Back to sign in
              </button>
              <span className="text-zinc-400">Codes are single-use</span>
            </div>
          </form>
        ) : (
          <form onSubmit={handleAuthSubmit} className="p-6 space-y-4">
            {notice && (
              <div className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
                {notice}
              </div>
            )}
            {error && (
              <div className="rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
                {error}
              </div>
            )}

            <div>
              <label className="block text-xs font-medium text-zinc-700 mb-1">Email</label>
              <input
                type="email"
                required
                autoComplete="username"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="admin@clinic.org"
                className="w-full rounded-md border border-zinc-300 px-3 py-2 text-xs text-zinc-900 focus:border-zinc-900 focus:outline-none"
              />
            </div>

            <div>
              <div className="flex items-center justify-between mb-1">
                <label className="block text-xs font-medium text-zinc-700">
                  Password (min 8 chars)
                </label>
                {initialized && (
                  <button
                    type="button"
                    onClick={() => {
                      setError(null);
                      setNotice(null);
                      setPassword("");
                      setConfirmPassword("");
                      setView("forgot");
                    }}
                    className="text-[11px] font-medium text-zinc-600 hover:text-zinc-900 underline decoration-zinc-300"
                  >
                    Forgot password?
                  </button>
                )}
              </div>
              <input
                type="password"
                required
                minLength={8}
                autoComplete={initialized ? "current-password" : "new-password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="w-full rounded-md border border-zinc-300 px-3 py-2 text-xs text-zinc-900 focus:border-zinc-900 focus:outline-none"
              />
            </div>

            {!initialized && (
              <div>
                <label className="block text-xs font-medium text-zinc-700 mb-1">
                  Confirm Password
                </label>
                <input
                  type="password"
                  required
                  minLength={8}
                  autoComplete="new-password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  className="w-full rounded-md border border-zinc-300 px-3 py-2 text-xs text-zinc-900 focus:border-zinc-900 focus:outline-none"
                />
              </div>
            )}

            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded-md bg-zinc-900 py-2 text-xs font-medium text-white hover:bg-zinc-800 disabled:opacity-50"
            >
              {submitting
                ? initialized
                  ? "Signing in..."
                  : "Creating admin..."
                : initialized
                  ? "Sign in"
                  : "Complete setup & sign in"}
            </button>
          </form>
        )}
      </div>
    </div>
  );
};
