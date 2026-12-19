import React, { useEffect, useState } from "react";
import { Save, Shield } from "lucide-react";
import { api, type PlatformSettings } from "../api/client";

export function SettingsPage({
  settings,
  onUpdated,
}: {
  settings: PlatformSettings;
  onUpdated: (s: PlatformSettings) => void;
}) {
  const [form, setForm] = useState<PlatformSettings>(settings);
  const [saved, setSaved] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api.getSettings().then(setForm).catch(() => {});
  }, []);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr(null);
    try {
      const next = await api.updateSettings(form);
      setForm(next);
      onUpdated(next);
      setSaved(true);
      setTimeout(() => setSaved(false), 2000);
    } catch (e: any) {
      setErr(e.message);
    }
  };

  return (
    <div className="max-w-3xl mx-auto space-y-5">
      <h1 className="text-2xl font-semibold">Platform Settings</h1>
      <div className="rounded-md border border-emerald-300 dark:border-emerald-800 bg-emerald-50 dark:bg-emerald-950/40 p-4 text-xs flex items-start gap-2">
        <Shield className="w-4 h-4 shrink-0 mt-0.5 text-emerald-700 dark:text-emerald-300" />
        <span>
          Offline by default: network fetching and sandboxed builds default to OFF. Candidate names, email, college, city, file names, and upload order never enter scoring or logs.
        </span>
      </div>
      {err && <div role="alert" className="rounded bg-rose-50 p-3 text-xs text-rose-800 border border-rose-300">{err}</div>}
      {saved && <div className="rounded bg-emerald-50 p-3 text-xs text-emerald-800 border border-emerald-300">Settings saved.</div>}
      <form onSubmit={handleSave} className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-4 text-sm">
        <label className="flex items-center justify-between">
          <span>Blind mode (default ON)</span>
          <input type="checkbox" checked={form.blind_mode} onChange={(e) => setForm({ ...form, blind_mode: e.target.checked })} />
        </label>
        <label className="flex items-center justify-between">
          <span>Enable network repository fetching (default OFF)</span>
          <input type="checkbox" checked={form.network_fetch_enabled} onChange={(e) => setForm({ ...form, network_fetch_enabled: e.target.checked })} />
        </label>
        <label className="flex items-center justify-between">
          <span>Enable sandboxed container builds (default OFF)</span>
          <input type="checkbox" checked={form.sandbox_build_enabled} onChange={(e) => setForm({ ...form, sandbox_build_enabled: e.target.checked })} />
        </label>
        <div>
          <label htmlFor="retention-days" className="block text-xs font-medium mb-1">Retention days</label>
          <input id="retention-days" type="number" min={1} max={3650} value={form.retention_days} onChange={(e) => setForm({ ...form, retention_days: Number(e.target.value) })} className="rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-1.5 text-sm w-32" />
        </div>
        <button type="submit" className="inline-flex items-center gap-1.5 rounded bg-indigo-600 text-white px-4 py-2 text-sm font-medium">
          <Save className="w-4 h-4" /> Save settings
        </button>
      </form>
    </div>
  );
}
