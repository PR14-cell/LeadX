"use client";

import React, { useState } from "react";
import { Lock, ShieldCheck } from "lucide-react";
import { AuthUser, bootstrapAdmin, loginUser } from "../lib/api";

interface AuthGateModalProps {
  initialized: boolean;
  standaloneMode: boolean;
  onAuthenticated: (user: AuthUser) => void;
}

export const AuthGateModal: React.FC<AuthGateModalProps> = ({
  initialized,
  standaloneMode,
  onAuthenticated,
}) => {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!initialized && password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }
    setSubmitting(true);
    try {
      const user = initialized
        ? await loginUser(email.trim(), password)
        : await bootstrapAdmin(email.trim(), password);
      setPassword("");
      setConfirmPassword("");
      onAuthenticated(user);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-zinc-950/50 backdrop-blur-xs p-4">
      <div className="w-full max-w-md rounded-xl border border-zinc-200 bg-white shadow-xl overflow-hidden">
        <div className="border-b border-zinc-100 bg-zinc-50 px-6 py-4 flex items-center space-x-2.5">
          {initialized ? (
            <Lock className="h-4 w-4 text-zinc-700" />
          ) : (
            <ShieldCheck className="h-4 w-4 text-emerald-700" />
          )}
          <div>
            <h2 className="text-sm font-semibold text-zinc-900">
              {initialized ? "Sign in to LeadX" : "Create LeadX Administrator"}
            </h2>
            <p className="text-[11px] text-zinc-500">
              {initialized
                ? "JWT authentication and RBAC protect saved leads, searches, and API secrets."
                : standaloneMode
                  ? "First-run standalone setup. Creates your encrypted local admin account."
                  : "One-time setup to create the initial administrator account."}
            </p>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="p-6 space-y-4">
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
            <label className="block text-xs font-medium text-zinc-700 mb-1">
              Password (min 8 chars)
            </label>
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
      </div>
    </div>
  );
};
