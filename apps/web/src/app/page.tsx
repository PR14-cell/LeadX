"use client";

import React, { useEffect, useRef, useState } from "react";
import { Sidebar, NavTab } from "../components/Sidebar";
import { ExtractorForm } from "../components/ExtractorForm";
import { SpreadsheetDataGrid } from "../components/SpreadsheetDataGrid";
import { HistoryView } from "../components/HistoryView";
import { IntelligenceDashboard } from "../components/IntelligenceDashboard";
import { BulkEnricher } from "../components/BulkEnricher";
import { ApiSnippetsView } from "../components/ApiSnippetsView";
import { LeadDetailPanel } from "../components/LeadDetailPanel";
import { ApiConnectionsModal } from "../components/ApiConnectionsModal";
import { AuthGateModal } from "../components/AuthGateModal";
import { RecoveryCodesModal } from "../components/RecoveryCodesModal";
import {
  AuthStatus,
  AuthUser,
  Practice,
  RuntimeApiOverrides,
  IntegrationsStatus,
  SecretsStatus,
  DiscoveryResult,
  SearchHistoryItem,
  fetchAuthStatus,
  fetchCurrentUser,
  logoutUser,
  setUnauthorizedHandler,
  fetchSavedLeads,
  upsertSavedLeads,
  updateSavedLeadStatus,
  updateSavedLeadCrm,
  enrichSavedLead,
  clearSavedLeadsApi,
  fetchIntegrationsStatus,
  fetchSearchHistory,
  loadHistoryRun,
  deleteHistoryRun,
  warmHistoryCache,
  discoverAllSourceLeads,
  deduplicateLeadsDoubleCheck,
} from "../lib/api";
import { KeyRound } from "lucide-react";

export default function App() {
  const [currentTab, setCurrentTab] = useState<NavTab>("extractor");
  const [practices, setPractices] = useState<Practice[]>([]);
  const practicesRef = useRef<Practice[]>([]);
  practicesRef.current = practices;
  const toastTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const initialSavedLoadRef = useRef<Promise<void> | null>(null);
  const saveQueueRef = useRef<Promise<void>>(Promise.resolve());
  const [historyItems, setHistoryItems] = useState<SearchHistoryItem[]>([]);
  const [selectedPractice, setSelectedPractice] = useState<Practice | null>(null);
  const [warmingCache, setWarmingCache] = useState(false);
  const [refreshingHistory, setRefreshingHistory] = useState(false);
  const [toastMessage, setToastMessage] = useState<string | null>(null);
  const [isConnectionsOpen, setIsConnectionsOpen] = useState(false);
  const [isRecoveryCodesOpen, setIsRecoveryCodesOpen] = useState(false);
  const [apiOverrides] = useState<RuntimeApiOverrides>({});
  const [integrationsStatus, setIntegrationsStatus] = useState<IntegrationsStatus | null>(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [authStatus, setAuthStatus] = useState<AuthStatus | null>(null);
  const [currentUser, setCurrentUser] = useState<AuthUser | null>(null);
  const [authBannerError, setAuthBannerError] = useState<string | null>(null);

  const showToast = (msg: string) => {
    if (toastTimerRef.current) {
      clearTimeout(toastTimerRef.current);
    }
    setToastMessage(msg);
    toastTimerRef.current = setTimeout(() => {
      setToastMessage(null);
      toastTimerRef.current = null;
    }, 3500);
  };

  const refreshHistory = (notify = false) => {
    setRefreshingHistory(true);
    fetchSearchHistory()
      .then((rows) => {
        setHistoryItems(rows);
        if (notify) showToast(`History synced (${rows.length} runs)`);
      })
      .catch(() => {})
      .finally(() => setRefreshingHistory(false));
  };

  const refreshIntegrationsStatus = () => {
    fetchIntegrationsStatus()
      .then(setIntegrationsStatus)
      .catch(() => {});
  };

  const loadWorkspaceData = () => {
    const savedPromise = fetchSavedLeads()
      .then((saved) => {
        practicesRef.current = saved;
        setPractices(saved);
      })
      .catch(() => {
        // Keep ref intact on transient fetch errors
      });
    initialSavedLoadRef.current = savedPromise;
    refreshIntegrationsStatus();
    refreshHistory();
  };

  const bootstrapSession = () => {
    setAuthLoading(true);
    setAuthBannerError(null);
    Promise.all([fetchAuthStatus(), fetchCurrentUser()])
      .then(([status, user]) => {
        setAuthStatus(status);
        setCurrentUser(user);
        if (user) {
          loadWorkspaceData();
        }
      })
      .catch((err: unknown) => {
        setAuthBannerError(
          err instanceof Error ? err.message : "Could not reach LeadX authentication service."
        );
      })
      .finally(() => setAuthLoading(false));
  };

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setCurrentUser(null);
      setSelectedPractice(null);
      setToastMessage("Session expired — please sign in again.");
      fetchAuthStatus().then(setAuthStatus).catch(() => {});
    });
    bootstrapSession();
    return () => {
      setUnauthorizedHandler(null);
      if (toastTimerRef.current) {
        clearTimeout(toastTimerRef.current);
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (currentUser && currentTab === "history") {
      refreshHistory();
    }
    if (currentUser && (currentTab === "bulk" || currentTab === "extractor")) {
      refreshIntegrationsStatus();
    }
  }, [currentTab, currentUser]);

  useEffect(() => {
    if (!currentUser || integrationsStatus?.cms_npi_health !== "paused") return;
    const timer = setInterval(() => {
      refreshIntegrationsStatus();
    }, 15000);
    return () => clearInterval(timer);
  }, [currentUser, integrationsStatus?.cms_npi_health]);

  const handleSignOut = async () => {
    try {
      await logoutUser();
    } catch {
      // Ignore network errors when clearing session state
    }
    setCurrentUser(null);
    setPractices([]);
    setHistoryItems([]);
    setSelectedPractice(null);
    setIntegrationsStatus(null);
    fetchAuthStatus().then(setAuthStatus).catch(() => {});
  };

  const mergeIntoSavedLeads = (incoming: Practice[]) => {
    const run = async () => {
      if (initialSavedLoadRef.current) {
        await initialSavedLoadRef.current;
      }
      const existingByKey = new Map<string, Practice>();
      const makeKey = (p: Practice) =>
        `${(p.facility_name || p.name).toLowerCase()}|${(p.primary_phone || "").replace(/\D/g, "").slice(-10)}|${p.npi || ""}`;
      for (const prev of practicesRef.current) {
        existingByKey.set(makeKey(prev), prev);
      }
      const mergedIncoming: Practice[] = [];
      const seen = new Set<string>();
      const nextOut: Practice[] = [];
      for (const item of incoming) {
        const key = makeKey(item);
        if (seen.has(key)) continue;
        seen.add(key);
        const existing = existingByKey.get(key);
        const preservedStatus =
          existing?.outreach_status && existing.outreach_status !== "new"
            ? existing.outreach_status
            : item.outreach_status || existing?.outreach_status || "new";
        const merged = existing
          ? { ...existing, ...item, id: existing.id, outreach_status: preservedStatus }
          : { ...item, outreach_status: preservedStatus };
        mergedIncoming.push(merged);
        nextOut.push(merged);
      }
      for (const prev of practicesRef.current) {
        const key = makeKey(prev);
        if (!seen.has(key)) {
          seen.add(key);
          nextOut.push(prev);
        }
      }
      practicesRef.current = nextOut;
      setPractices(nextOut);
      if (mergedIncoming.length > 0) {
        await upsertSavedLeads(mergedIncoming, false).catch((err) => {
          showToast(err instanceof Error ? err.message : "Could not save leads to server");
        });
      }
    };
    saveQueueRef.current = saveQueueRef.current.then(run, run);
    return saveQueueRef.current;
  };

  const handleExtractionComplete = (result: DiscoveryResult) => {
    void mergeIntoSavedLeads(result.items);
    refreshHistory();
    refreshIntegrationsStatus();
    const cacheNote = result.from_cache ? " (from cache)" : "";
    showToast(`Loaded ${result.items.length} leads${cacheNote}`);
  };

  const handleScoreUpdated = (updatedPractice: Practice) => {
    const prevList = practicesRef.current;
    const prevSelected = selectedPractice;
    const next = prevList.map((p) =>
      p.id === updatedPractice.id ? { ...p, ...updatedPractice } : p
    );
    practicesRef.current = next;
    setPractices(next);
    if (selectedPractice && selectedPractice.id === updatedPractice.id) {
      setSelectedPractice(updatedPractice);
    }
    upsertSavedLeads([updatedPractice], false)
      .then(() => {
        showToast(`Updated score for ${updatedPractice.name}`);
      })
      .catch((err) => {
        practicesRef.current = prevList;
        setPractices(prevList);
        if (prevSelected && prevSelected.id === updatedPractice.id) {
          setSelectedPractice(prevSelected);
        }
        showToast(err instanceof Error ? err.message : "Could not save updated score");
      });
  };

  const handleUpdateOutreachStatus = (id: string, status: Practice["outreach_status"]) => {
    const prevList = practicesRef.current;
    const next = prevList.map((p) =>
      p.id === id ? { ...p, outreach_status: status } : p
    );
    practicesRef.current = next;
    setPractices(next);
    updateSavedLeadStatus(id, status).catch((err) => {
      practicesRef.current = prevList;
      setPractices(prevList);
      showToast(err instanceof Error ? err.message : "Could not update lead status");
    });
  };

  const handleUpdateLeadCrm = async (
    id: string,
    patch: {
      outreach_status?: Practice["outreach_status"];
      crm_notes?: string;
      crm_tags?: string[];
      follow_up_date?: string;
    }
  ) => {
    const prevList = practicesRef.current;
    const prevSelected = selectedPractice;
    const next = prevList.map((p) =>
      p.id === id ? { ...p, ...patch } : p
    );
    practicesRef.current = next;
    setPractices(next);
    if (selectedPractice?.id === id) {
      setSelectedPractice({ ...selectedPractice, ...patch });
    }
    try {
      await updateSavedLeadCrm(id, patch);
      showToast("Saved lead notes & CRM fields");
    } catch (err) {
      practicesRef.current = prevList;
      setPractices(prevList);
      if (prevSelected?.id === id) {
        setSelectedPractice(prevSelected);
      }
      showToast(err instanceof Error ? err.message : "Could not save CRM fields");
    }
  };

  const handleEnrichSingleLead = async (id: string) => {
    try {
      const updated = await enrichSavedLead(id);
      const next = practicesRef.current.map((p) =>
        p.id === id ? { ...p, ...updated } : p
      );
      practicesRef.current = next;
      setPractices(next);
      if (selectedPractice?.id === id) {
        setSelectedPractice({ ...selectedPractice, ...updated });
      }
      showToast(`Enriched ${updated.facility_name || updated.name}`);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Lead enrichment failed");
    }
  };

  const handleReplaceLeadsAfterMerge = async (mergedList: Practice[], removedCount: number) => {
    const prevList = practicesRef.current;
    try {
      practicesRef.current = mergedList;
      setPractices(mergedList);
      await upsertSavedLeads(mergedList, true);
      showToast(`Merged ${removedCount} duplicate lead(s)`);
    } catch (err) {
      practicesRef.current = prevList;
      setPractices(prevList);
      showToast(err instanceof Error ? err.message : "Could not persist merged leads");
    }
  };

  const handleDeduplicate = async () => {
    const prevList = practicesRef.current;
    try {
      const res = await deduplicateLeadsDoubleCheck(prevList);
      practicesRef.current = res.items;
      setPractices(res.items);
      await upsertSavedLeads(res.items, true);
      if (res.duplicates_removed > 0) {
        showToast(
          `Removed ${res.duplicates_removed} duplicate(s) (${res.matched_rules.slice(0, 2).join(", ")})`
        );
      } else {
        showToast("No duplicates found (double-validation passed)");
      }
    } catch (err) {
      practicesRef.current = prevList;
      setPractices(prevList);
      showToast(err instanceof Error ? err.message : "Deduplication failed");
    }
  };

  const handleClearSavedLeads = async () => {
    const prevList = practicesRef.current;
    try {
      await clearSavedLeadsApi();
      practicesRef.current = [];
      setPractices([]);
      showToast("Cleared saved leads");
    } catch (err) {
      practicesRef.current = prevList;
      setPractices(prevList);
      showToast(err instanceof Error ? err.message : "Could not clear saved leads");
    }
  };

  const handleLoadHistoryRun = async (runId: string) => {
    try {
      const result = await loadHistoryRun(runId);
      await mergeIntoSavedLeads(result.items);
      setCurrentTab("leads");
      showToast(`Loaded ${result.items.length} saved leads from history`);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Could not load saved history entry.");
    }
  };

  const handleRevalidateHistoryRun = async (item: SearchHistoryItem) => {
    try {
      showToast(`Revalidating "${item.query_summary}"...`);
      const parsedCats = item.category
        .split(",")
        .map((c) => c.trim())
        .filter(Boolean);
      const parsedStates =
        item.state === "MULTI"
          ? ["ALL"]
          : item.state
              .split(",")
              .map((s) => s.trim())
              .filter(Boolean);
      const fresh = await discoverAllSourceLeads({
        category: parsedCats[0] || item.category,
        categories: parsedCats.length > 0 ? parsedCats : [item.category],
        country: item.country,
        state: parsedStates[0] || "ALL",
        states: parsedStates.length > 0 ? parsedStates : ["ALL"],
        city: item.city || undefined,
        postal_code: item.postal_code || undefined,
        office_size: (item.office_size as any) || "any",
        limit: Math.max(item.total_count, 10),
        force_refresh: true,
        sources: {
          npi: (item.country === "US" || item.country === "ALL") && cmsNpiActive,
          google_maps: googleMapsActive,
          websites: true,
          search_engines: true,
          social_media: true,
          doximity: item.country === "US" || item.country === "ALL",
          ai_cross_reference: true,
        },
        api_overrides: apiOverrides,
      });
      await mergeIntoSavedLeads(fresh.items);
      refreshHistory();
      showToast(`Revalidated ${fresh.items.length} fresh leads`);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Revalidation failed.");
    }
  };

  const handleDeleteHistoryRun = async (runId: string) => {
    try {
      await deleteHistoryRun(runId);
      setHistoryItems((prev) => prev.filter((h) => h.id !== runId));
      showToast("Removed history entry");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Could not delete history entry");
    }
  };

  const handleWarmHistoryCache = async () => {
    setWarmingCache(true);
    try {
      showToast("Slowly refreshing recent cached queries...");
      const res = await warmHistoryCache(3);
      refreshHistory();
      if (res.stopped_early) {
        showToast(`Warmed ${res.warmed_count} queries; paused early due to rate limits.`);
      } else {
        showToast(`Warmed ${res.warmed_count} recent queries into cache`);
      }
    } catch {
      alert("Slow cache warmup failed.");
    } finally {
      setWarmingCache(false);
    }
  };

  const cmsNpiActive = Boolean(integrationsStatus?.cms_npi_configured);
  const googleMapsActive = Boolean(integrationsStatus?.google_maps_configured);
  const aiBrainActive = Boolean(
    integrationsStatus?.gemini_configured || integrationsStatus?.openai_configured
  );
  const canManageSecrets = Boolean(
    currentUser?.roles.includes("admin") ||
      currentUser?.permissions.includes("secrets:read") ||
      currentUser?.permissions.includes("secrets:write")
  );

  const tabTitles: Record<NavTab, string> = {
    extractor: "Search",
    leads: "Saved leads",
    history: "History",
    intelligence: "Intelligence",
    bulk: "Bulk lookup & CSV",
    api: "API",
  };

  return (
    <div className="flex min-h-screen bg-zinc-50 text-zinc-900 antialiased">
      {!authLoading && authStatus && !currentUser && (
        <AuthGateModal
          initialized={authStatus.initialized}
          standaloneMode={authStatus.standalone_mode}
          onAuthenticated={(user) => {
            setCurrentUser(user);
            setAuthStatus((prev) => (prev ? { ...prev, initialized: true } : prev));
            loadWorkspaceData();
            showToast(`Signed in as ${user.email}`);
          }}
        />
      )}

      {toastMessage && (
        <div className="fixed bottom-5 right-5 z-50 rounded-md border border-zinc-800 bg-zinc-900 px-3.5 py-2 text-xs font-medium text-white shadow-sm">
          {toastMessage}
        </div>
      )}

      <Sidebar
        currentTab={currentTab}
        onSelectTab={setCurrentTab}
        totalLeadsCount={practices.length}
        historyCount={historyItems.length}
        cmsNpiActive={cmsNpiActive}
        cmsNpiHealth={integrationsStatus?.cms_npi_health}
        cmsNpiCooldownSec={integrationsStatus?.cms_npi_cooldown_sec}
        cmsNpiHealthMessage={integrationsStatus?.cms_npi_health_message}
        googleMapsActive={googleMapsActive}
        aiBrainActive={aiBrainActive}
        onOpenConnections={() => setIsConnectionsOpen(true)}
        currentUser={currentUser}
        canManageSecrets={canManageSecrets}
        onOpenRecoveryCodes={() => setIsRecoveryCodesOpen(true)}
        onSignOut={handleSignOut}
      />

      <div className="flex-1 flex flex-col min-w-0 overflow-y-auto">
        <header className="sticky top-0 z-20 flex h-12 items-center justify-between border-b border-zinc-200 bg-white px-6">
          <div className="text-xs font-medium text-zinc-500">
            <span className="text-zinc-900 font-semibold">{tabTitles[currentTab]}</span>
          </div>

          <div className="flex items-center space-x-2">
            {canManageSecrets && (
              <button
                onClick={() => setIsConnectionsOpen(true)}
                className="hidden sm:inline-flex items-center space-x-1.5 rounded-md border border-zinc-200 bg-white px-2.5 py-1 text-xs font-medium text-zinc-700 hover:bg-zinc-50"
              >
                <KeyRound className="h-3.5 w-3.5 text-zinc-500" />
                <span>API Keys</span>
              </button>
            )}
          </div>
        </header>

        <main className="flex-1 p-6">
          {authBannerError && (
            <div className="mb-4 flex items-center justify-between rounded-md border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-800">
              <span>{authBannerError}</span>
              <button
                type="button"
                onClick={bootstrapSession}
                className="ml-3 rounded border border-rose-300 bg-white px-2.5 py-1 text-[11px] font-medium text-rose-800 hover:bg-rose-100"
              >
                Retry
              </button>
            </div>
          )}
          <div className={currentTab === "extractor" ? "" : "hidden"}>
            <ExtractorForm
              onExtractionComplete={handleExtractionComplete}
              onViewGrid={() => setCurrentTab("leads")}
              onSelectPractice={(practice) => setSelectedPractice(practice)}
              apiOverrides={apiOverrides}
              cmsNpiActive={cmsNpiActive}
              googleMapsActive={googleMapsActive}
              onOpenConnections={() => setIsConnectionsOpen(true)}
              isAuthenticated={Boolean(currentUser)}
            />
          </div>

          {currentTab === "leads" && (
            <SpreadsheetDataGrid
              practices={practices}
              onSelectPractice={(practice) => setSelectedPractice(practice)}
              onUpdateOutreachStatus={handleUpdateOutreachStatus}
              onUpdateLeadCrm={handleUpdateLeadCrm}
              onEnrichLead={handleEnrichSingleLead}
              onDeduplicate={handleDeduplicate}
              onApplyMerge={handleReplaceLeadsAfterMerge}
              onClearAll={handleClearSavedLeads}
              onNotify={showToast}
            />
          )}

          {currentTab === "history" && (
            <HistoryView
              items={historyItems}
              warmingCache={warmingCache}
              refreshing={refreshingHistory}
              onLoadRun={handleLoadHistoryRun}
              onRevalidateRun={handleRevalidateHistoryRun}
              onDeleteRun={handleDeleteHistoryRun}
              onRefreshList={() => refreshHistory(true)}
              onWarmCache={handleWarmHistoryCache}
            />
          )}

          {currentTab === "intelligence" && (
            <IntelligenceDashboard
              canAdmin={canManageSecrets}
              onNotify={(msg) => showToast(msg)}
            />
          )}

          {currentTab === "bulk" && (
            <BulkEnricher
              onAddLeadsToGrid={(newLeads) => {
                mergeIntoSavedLeads(newLeads);
                if (newLeads.length > 0) {
                  showToast(`Saved ${newLeads.length} leads`);
                }
              }}
              onViewGrid={() => setCurrentTab("leads")}
              onStatusChanged={refreshIntegrationsStatus}
            />
          )}

          {currentTab === "api" && (
            <ApiSnippetsView onOpenConnections={() => setIsConnectionsOpen(true)} />
          )}
        </main>
      </div>

      <ApiConnectionsModal
        isOpen={isConnectionsOpen}
        onClose={() => setIsConnectionsOpen(false)}
        onSaved={(nextStatus: SecretsStatus) => {
          setIntegrationsStatus({
            npi_registry_status: nextStatus.npi_registry_status,
            npi_registry_url: nextStatus.npi_registry_url,
            cms_npi_configured: nextStatus.cms_nppes.configured,
            google_maps_configured: nextStatus.google_maps.configured,
            gemini_configured: nextStatus.gemini.configured,
            openai_configured: nextStatus.openai.configured,
            active_ai_model: nextStatus.active_ai_model,
          });
          refreshIntegrationsStatus();
          showToast("API settings saved privately on server");
        }}
      />

      <LeadDetailPanel
        practice={selectedPractice}
        onClose={() => setSelectedPractice(null)}
        onScoreUpdated={handleScoreUpdated}
        apiOverrides={apiOverrides}
      />

      {currentUser && (
        <RecoveryCodesModal
          isOpen={isRecoveryCodesOpen}
          userEmail={currentUser.email}
          onClose={() => setIsRecoveryCodesOpen(false)}
        />
      )}
    </div>
  );
}
