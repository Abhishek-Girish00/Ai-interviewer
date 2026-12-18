import React from "react";
import { Link, useLocation } from "react-router-dom";
import { Eye, EyeOff, Moon, Sun, ShieldCheck, FlaskConical, BarChart3, PlusCircle, LayoutDashboard, Settings as SettingsIcon } from "lucide-react";
import type { Settings } from "../types";

export function Layout({
  children,
  settings,
  onToggleBlind,
  darkMode,
  onToggleDark,
  engineVersion,
}: {
  children: React.ReactNode;
  settings: Settings | null;
  onToggleBlind: () => void;
  darkMode: boolean;
  onToggleDark: () => void;
  engineVersion?: string | null;
}) {
  const loc = useLocation();
  const nav = [
    { to: "/", label: "Dashboard", icon: <LayoutDashboard className="w-4 h-4" /> },
    { to: "/new", label: "New Interview", icon: <PlusCircle className="w-4 h-4" /> },
    { to: "/ranking", label: "Rank Candidates", icon: <BarChart3 className="w-4 h-4" /> },
    { to: "/lab", label: "Evaluation Lab", icon: <FlaskConical className="w-4 h-4" /> },
    { to: "/settings", label: "Settings", icon: <SettingsIcon className="w-4 h-4" /> },
  ];

  const isPortal = loc.pathname.startsWith("/portal/");
  if (isPortal) {
    return <main className="min-h-screen bg-slate-50 dark:bg-slate-950">{children}</main>;
  }

  return (
    <div className="min-h-screen flex flex-col">
      <header className="sticky top-0 z-30 border-b border-slate-200 dark:border-slate-800 bg-white/95 dark:bg-slate-900/95 backdrop-blur">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 h-14 flex items-center justify-between gap-4">
          <div className="flex items-center gap-6">
            <Link to="/" className="flex items-center gap-2 font-semibold text-slate-900 dark:text-slate-100">
              <ShieldCheck className="w-5 h-5 text-indigo-600 dark:text-indigo-400" />
              <span>AI Interviewer Studio</span>
            </Link>
            <nav aria-label="Main navigation" className="hidden md:flex items-center gap-1">
              {nav.map((item) => {
                const active = loc.pathname === item.to;
                return (
                  <Link
                    key={item.to}
                    to={item.to}
                    className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm font-medium transition-colors ${
                      active
                        ? "bg-indigo-50 dark:bg-indigo-950 text-indigo-700 dark:text-indigo-300"
                        : "text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
                    }`}
                  >
                    {item.icon}
                    <span>{item.label}</span>
                  </Link>
                );
              })}
            </nav>
          </div>

          <div className="flex items-center gap-2">
            {engineVersion && (
              <span className="hidden lg:inline-flex items-center rounded bg-slate-100 dark:bg-slate-800 px-2 py-0.5 text-xs font-mono text-slate-600 dark:text-slate-400">
                engine v{engineVersion}
              </span>
            )}
            <button
              type="button"
              onClick={onToggleBlind}
              aria-pressed={settings?.blind_mode ?? true}
              title="Toggle Blind Review Mode (hides real name in UI; identity never reaches engine)"
              className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-xs font-medium cursor-pointer ${
                settings?.blind_mode ?? true
                  ? "border-emerald-300 dark:border-emerald-800 bg-emerald-50 dark:bg-emerald-950 text-emerald-800 dark:text-emerald-200"
                  : "border-amber-300 dark:border-amber-800 bg-amber-50 dark:bg-amber-950 text-amber-800 dark:text-amber-200"
              }`}
            >
              {settings?.blind_mode ?? true ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
              <span>Blind Mode: {settings?.blind_mode ?? true ? "ON" : "OFF"}</span>
            </button>
            <button
              type="button"
              onClick={onToggleDark}
              aria-label="Toggle dark theme"
              className="p-2 rounded-md border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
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
