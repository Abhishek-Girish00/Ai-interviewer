import React, { useEffect, useState } from "react";
import { api, type PlatformSettings } from "./api/client";
import { Shell, type NavTab } from "./components/Shell";
import { JobsPage } from "./pages/JobsPage";
import { BatchesPage } from "./pages/BatchesPage";
import { CandidateDrawer } from "./components/CandidateDrawer";
import { EvidenceViewer, type EvidenceTarget } from "./components/EvidenceViewer";

export function App() {
  const [tab, setTab] = useState<NavTab>("batches");
  const [darkMode, setDarkMode] = useState(false);
  const [settings, setSettings] = useState<PlatformSettings>({
    blind_mode: true,
    network_fetch_enabled: false,
    sandbox_build_enabled: false,
    allowed_hosts: ["github.com", "gitlab.com", "bitbucket.org"],
    retention_days: 30,
  });
  const [drawerCandidateId, setDrawerCandidateId] = useState<string | null>(null);
  const [drawerJobId, setDrawerJobId] = useState<string | null>(null);
  const [evidenceTarget, setEvidenceTarget] = useState<EvidenceTarget | null>(null);
  const [refreshTick, setRefreshTick] = useState(0);

  useEffect(() => {
    api.getSettings().then(setSettings).catch(() => {});
  }, []);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", darkMode);
  }, [darkMode]);

  const toggleBlind = async () => {
    const next = !settings.blind_mode;
    setSettings((s) => ({ ...s, blind_mode: next }));
    try {
      setSettings(await api.updateSettings({ blind_mode: next }));
    } catch {
      // ignore offline
    }
  };

  return (
    <Shell
      activeTab={tab}
      onSelectTab={setTab}
      blindMode={settings.blind_mode}
      onToggleBlind={toggleBlind}
      darkMode={darkMode}
      onToggleDark={() => setDarkMode((d) => !d)}
    >
      {tab === "batches" && (
        <BatchesPage
          key={refreshTick}
          onOpenCandidate={(cid, jid) => {
            setDrawerCandidateId(cid);
            setDrawerJobId(jid || null);
          }}
          onStartInterview={() => setTab("candidates")}
          onOpenRanking={() => setTab("candidates")}
        />
      )}
      {tab === "jobs" && <JobsPage />}
      {tab === "candidates" && (
        <div className="p-6 rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 text-sm">
          Candidates, interviews &amp; rankings workspace (Steps 14–15).
        </div>
      )}
      {tab === "settings" && (
        <div className="p-6 rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 text-sm">
          Settings view (Step 15).
        </div>
      )}

      <CandidateDrawer
        candidateId={drawerCandidateId}
        jobId={drawerJobId}
        blindMode={settings.blind_mode}
        onClose={() => setDrawerCandidateId(null)}
        onOpenEvidence={setEvidenceTarget}
        onStartInterview={() => {
          setDrawerCandidateId(null);
          setTab("candidates");
        }}
        onChanged={() => setRefreshTick((n) => n + 1)}
      />
      <EvidenceViewer target={evidenceTarget} onClose={() => setEvidenceTarget(null)} />
    </Shell>
  );
}

export default App;
