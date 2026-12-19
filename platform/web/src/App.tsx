import React, { useEffect, useState } from "react";
import { api, type PlatformSettings } from "./api/client";
import { Shell, type NavTab } from "./components/Shell";
import { JobsPage } from "./pages/JobsPage";
import { BatchesPage } from "./pages/BatchesPage";
import { InterviewPage } from "./pages/InterviewPage";
import { PortalPage } from "./pages/PortalPage";
import { ReportView } from "./pages/ReportView";
import { CandidatesAndRankingPage } from "./pages/CandidatesAndRankingPage";
import { SourcingPage } from "./pages/SourcingPage";
import { SettingsPage } from "./pages/SettingsPage";
import { CandidateDrawer } from "./components/CandidateDrawer";
import { EvidenceViewer, type EvidenceTarget } from "./components/EvidenceViewer";

export function App() {
  const path = window.location.pathname;
  if (path.startsWith("/portal/")) {
    const token = decodeURIComponent(path.replace("/portal/", ""));
    return <PortalPage token={token} />;
  }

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
  const [activeInterviewId, setActiveInterviewId] = useState<string | null>(null);
  const [activeReportId, setActiveReportId] = useState<string | null>(null);
  const [evidenceTarget, setEvidenceTarget] = useState<EvidenceTarget | null>(null);
  const [refreshTick, setRefreshTick] = useState(0);
  const [appErr, setAppErr] = useState<string | null>(null);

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

  const launchInterview = async (candidateId: string, mode: "copilot" | "ai_only") => {
    setAppErr(null);
    try {
      const res = await api.startInterview({
        candidate_id: candidateId,
        mode,
        answer_source: mode === "ai_only" ? "simulated_persona" : "human_live",
        generate_portal_token: mode === "ai_only",
        ttl_hours: 72,
      });
      setDrawerCandidateId(null);
      setActiveReportId(null);
      setActiveInterviewId(res.interview.interview_id);
      setTab("candidates");
    } catch (e: any) {
      setAppErr(e.message);
    }
  };

  return (
    <Shell
      activeTab={tab}
      onSelectTab={(t) => {
        setTab(t);
        setActiveInterviewId(null);
        setActiveReportId(null);
      }}
      blindMode={settings.blind_mode}
      onToggleBlind={toggleBlind}
      darkMode={darkMode}
      onToggleDark={() => setDarkMode((d) => !d)}
    >
      {appErr && <div role="alert" className="mb-4 rounded border border-rose-300 bg-rose-50 p-3 text-xs text-rose-800">{appErr}</div>}

      {tab === "batches" && (
        <BatchesPage
          key={refreshTick}
          onOpenCandidate={(cid, jid) => {
            setDrawerCandidateId(cid);
            setDrawerJobId(jid || null);
          }}
          onStartInterview={launchInterview}
          onOpenRanking={() => {
            setActiveInterviewId(null);
            setActiveReportId(null);
            setTab("candidates");
          }}
        />
      )}
      {tab === "jobs" && <JobsPage />}
      {tab === "source" && <SourcingPage />}
      {tab === "candidates" && (
        activeReportId ? (
          <ReportView
            interviewId={activeReportId}
            onOpenEvidence={setEvidenceTarget}
            onBack={() => setActiveReportId(null)}
          />
        ) : activeInterviewId ? (
          <InterviewPage
            interviewId={activeInterviewId}
            onOpenEvidence={setEvidenceTarget}
            onOpenReport={(iid) => {
              setActiveInterviewId(null);
              setActiveReportId(iid);
            }}
            onBack={() => setActiveInterviewId(null)}
          />
        ) : (
          <CandidatesAndRankingPage
            onOpenReport={(iid) => setActiveReportId(iid)}
            onOpenInterview={(iid) => setActiveInterviewId(iid)}
          />
        )
      )}
      {tab === "settings" && <SettingsPage settings={settings} onUpdated={setSettings} />}

      <CandidateDrawer
        candidateId={drawerCandidateId}
        jobId={drawerJobId}
        blindMode={settings.blind_mode}
        onClose={() => setDrawerCandidateId(null)}
        onOpenEvidence={setEvidenceTarget}
        onStartInterview={launchInterview}
        onChanged={() => setRefreshTick((n) => n + 1)}
      />
      <EvidenceViewer target={evidenceTarget} onClose={() => setEvidenceTarget(null)} />
    </Shell>
  );
}

export default App;
