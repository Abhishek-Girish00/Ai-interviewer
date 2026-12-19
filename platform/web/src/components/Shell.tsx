import React from "react";
import { Layers, FileText, Users, Compass, Settings as SettingsIcon, Moon, Sun, Eye, EyeOff, ShieldCheck } from "lucide-react";

export type NavTab = "batches" | "jobs" | "candidates" | "source" | "settings";

export function Shell({
  activeTab,
  onSelectTab,
  blindMode,
  onToggleBlind,
  darkMode,
  onToggleDark,
  children,
}: {
  activeTab: NavTab;
  onSelectTab: (tab: NavTab) => void;
  blindMode: boolean;
  onToggleBlind: () => void;
  darkMode: boolean;
  onToggleDark: () => void;
  children: React.ReactNode;
}) {
  const items: Array<{ id: NavTab; label: string; icon: React.ReactNode }> = [
    { id: "batches", label: "Batches", icon: <Layers className="w-4 h-4" /> },
    { id: "jobs", label: "Job descriptions", icon: <FileText className="w-4 h-4" /> },
    { id: "candidates", label: "Candidates", icon: <Users className="w-4 h-4" /> },
    { id: "source", label: "Source", icon: <Compass className="w-4 h-4" /> },
    { id: "settings", label: "Settings", icon: <SettingsIcon className="w-4 h-4" /> },
  ];

  return (
    <div className="min-h-screen flex flex-col">
      <header className="sticky top-0 z-30 border-b border-slate-200 dark:border-slate-800 bg-white/95 dark:bg-slate-900/95 backdrop-blur">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 h-14 flex items-center justify-between gap-4">
          <div className="flex items-center gap-6">
            <div className="flex items-center gap-2 font-semibold text-slate-900 dark:text-slate-100">
              <ShieldCheck className="w-5 h-5 text-indigo-600 dark:text-indigo-400" />
              <span>AI Interviewer Platform</span>
            </div>
            <nav aria-label="Primary navigation" className="flex items-center gap-1">
              {items.map((item) => {
                const active = activeTab === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => onSelectTab(item.id)}
                    aria-current={active ? "page" : undefined}
                    className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium transition-colors ${
                      active
                        ? "bg-indigo-50 dark:bg-indigo-950 text-indigo-700 dark:text-indigo-300"
                        : "text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
                    }`}
                  >
                    {item.icon}
                    <span>{item.label}</span>
                  </button>
                );
              })}
            </nav>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onToggleBlind}
              aria-pressed={blindMode}
              className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-xs font-medium ${
                blindMode
                  ? "border-emerald-300 dark:border-emerald-800 bg-emerald-50 dark:bg-emerald-950 text-emerald-800 dark:text-emerald-200"
                  : "border-amber-300 dark:border-amber-800 bg-amber-50 dark:bg-amber-950 text-amber-800 dark:text-amber-200"
              }`}
            >
              {blindMode ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
              <span>Blind Mode: {blindMode ? "ON" : "OFF"}</span>
            </button>
            <button
              type="button"
              onClick={onToggleDark}
              aria-label="Toggle dark mode"
              className="p-2 rounded-md border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800"
            >
              {darkMode ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
            </button>
          </div>
        </div>
      </header>
      <main className="flex-1 max-w-7xl w-full mx-auto px-4 sm:px-6 py-6">{children}</main>
    </div>
  );
}
