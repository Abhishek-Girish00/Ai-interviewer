import React, { useEffect, useState } from "react";
import { api, type PlatformSettings } from "./api/client";
import { Shell, type NavTab } from "./components/Shell";
import { JobsPage } from "./pages/JobsPage";

export function App() {
  const [tab, setTab] = useState<NavTab>("jobs");
  const [darkMode, setDarkMode] = useState(false);
  const [settings, setSettings] = useState<PlatformSettings>({
    blind_mode: true,
    network_fetch_enabled: false,
    sandbox_build_enabled: false,
    allowed_hosts: ["github.com", "gitlab.com", "bitbucket.org"],
    retention_days: 30,
  });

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
      const updated = await api.updateSettings({ blind_mode: next });
      setSettings(updated);
    } catch {
      // keep local state if offline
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
      {tab === "jobs" && <JobsPage />}
      {tab === "batches" && (
        <div className="p-6 rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 text-sm">
          Batches workspace (Step 13).
        </div>
      )}
      {tab === "candidates" && (
        <div className="p-6 rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 text-sm">
          Candidates &amp; interviews workspace (Steps 13–15).
        </div>
      )}
      {tab === "settings" && (
        <div className="p-6 rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 text-sm">
          Settings view (Step 15).
        </div>
      )}
    </Shell>
  );
}

export default App;
