import React, { useEffect, useState } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { api } from "./api";
import { EvidenceDrawer } from "./components/EvidenceDrawer";
import { Layout } from "./components/Layout";
import { DashboardPage } from "./pages/DashboardPage";
import { WizardPage } from "./pages/WizardPage";
import { CopilotPage } from "./pages/CopilotPage";
import { AiOnlyPage } from "./pages/AiOnlyPage";
import { PortalPage } from "./pages/PortalPage";
import { ReportPage } from "./pages/ReportPage";
import { RankingPage } from "./pages/RankingPage";
import { ReplayPage } from "./pages/ReplayPage";
import { LabPage } from "./pages/LabPage";
import { SettingsPage } from "./pages/SettingsPage";
import type { EvidenceRef, Settings } from "./types";

export function App() {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [engineVersion, setEngineVersion] = useState<string | null>(null);
  const [darkMode, setDarkMode] = useState(false);
  const [evidenceTarget, setEvidenceTarget] = useState<{ interviewId: string; ev: EvidenceRef } | null>(null);

  useEffect(() => {
    api.health().then((h) => {
      setSettings(h.settings);
      setEngineVersion(h.engine_version || null);
    });
  }, []);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", darkMode);
  }, [darkMode]);

  const handleToggleBlind = async () => {
    if (!settings) return;
    const updated = await api.patchSettings({ blind_mode: !settings.blind_mode });
    setSettings(updated);
  };

  const onOpenEvidence = (interviewId: string, ev: EvidenceRef) => {
    setEvidenceTarget({ interviewId, ev });
  };

  return (
    <BrowserRouter>
      <Layout
        settings={settings}
        onToggleBlind={handleToggleBlind}
        darkMode={darkMode}
        onToggleDark={() => setDarkMode((d) => !d)}
        engineVersion={engineVersion}
      >
        <Routes>
          <Route path="/" element={<DashboardPage settings={settings} />} />
          <Route path="/new" element={<WizardPage settings={settings} />} />
          <Route path="/interviews/:id/copilot" element={<CopilotPage onOpenEvidence={onOpenEvidence} />} />
          <Route path="/interviews/:id/ai-only" element={<AiOnlyPage settings={settings} />} />
          <Route path="/portal/:id" element={<PortalPage />} />
          <Route path="/interviews/:id/report" element={<ReportPage onOpenEvidence={onOpenEvidence} />} />
          <Route path="/interviews/:id/replay" element={<ReplayPage onOpenEvidence={onOpenEvidence} />} />
          <Route path="/ranking" element={<RankingPage />} />
          <Route path="/lab" element={<LabPage />} />
          <Route path="/settings" element={<SettingsPage settings={settings} onSettingsUpdated={setSettings} />} />
        </Routes>
      </Layout>
      <EvidenceDrawer target={evidenceTarget} onClose={() => setEvidenceTarget(null)} />
    </BrowserRouter>
  );
}

export default App;
