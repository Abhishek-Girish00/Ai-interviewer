import React, { useEffect, useState } from "react";
import { Shield, Save } from "lucide-react";
import { api } from "../api";
import type { Settings } from "../types";

export function SettingsPage({
  settings,
  onSettingsUpdated,
}: {
  settings: Settings | null;
  onSettingsUpdated: (s: Settings) => void;
}) {
  const [form, setForm] = useState<Settings | null>(settings);
  const [healthMeta, setHealthMeta] = useState<any>(null);
  const [saved, setSaved] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api.health().then((h) => {
      setHealthMeta(h);
      setForm(h.settings);
    });
  }, []);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!form) return;
    setErr(null);
    try {
      const updated = await api.patchSettings(form);
      setForm(updated);
      onSettingsUpdated(updated);
      setSaved(true);
      setTimeout(() => setSaved(false), 2500);
    } catch (e: any) {
      setErr(e.message);
    }
  };

  if (!form) return <div className="p-6 text-sm">Loading settings...</div>;

  return (
    <div className="max-w-3xl mx-auto space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Settings &amp; Isolation Controls</h1>
        <p className="text-sm text-slate-600 dark:text-slate-400">
          All data stays locally stored on this machine. No outbound telemetry or hosted APIs exist.
        </p>
      </div>

      <div className="rounded-md border border-emerald-300 dark:border-emerald-800 bg-emerald-50 dark:bg-emerald-950/50 p-4 text-xs space-y-1 text-emerald-950 dark:text-emerald-100">
        <div className="flex items-center gap-2 font-semibold">
          <Shield className="w-4 h-4" />
          <span>What Blind Mode &amp; Engine Quarantine Ignore</span>
        </div>
        <p>
          Candidate name, gender/pronouns, email, college/school names, location, and resume header blocks never enter scoring or ranking decisions.
          Even when Blind Mode UI display is toggled OFF for recruiters, the engine only ever sees sanitized document paths.
        </p>
      </div>

      {err && <div className="rounded bg-rose-50 dark:bg-rose-950 border border-rose-300 p-3 text-xs text-rose-800">{err}</div>}
      {saved && <div className="rounded bg-emerald-50 dark:bg-emerald-950 border border-emerald-300 p-3 text-xs text-emerald-800">Settings saved.</div>}

      <form onSubmit={handleSave} className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-4 text-sm">
        <label className="flex items-center justify-between gap-4">
          <span>
            <span className="font-medium block">Blind Review Mode (Default ON)</span>
            <span className="text-xs text-slate-500">Hides candidate real names across UI screens and blurs resume header lines.</span>
          </span>
          <input
            type="checkbox"
            checked={form.blind_mode}
            onChange={(e) => setForm({ ...form, blind_mode: e.target.checked })}
          />
        </label>

        <div className="grid sm:grid-cols-2 gap-4 pt-2 border-t border-slate-200 dark:border-slate-800">
          <div>
            <label htmlFor="s-engine-mode" className="block text-xs font-medium mb-1">Engine Execution Mode</label>
            <select
              id="s-engine-mode"
              value={form.engine_mode}
              onChange={(e) => setForm({ ...form, engine_mode: e.target.value as any })}
              className="w-full rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5 text-sm"
            >
              <option value="local">Local venv subprocess (copilots fast)</option>
              <option value="docker">Docker container (--network none --pull never -v /data:ro)</option>
            </select>
          </div>
          <div>
            <label htmlFor="s-docker-img" className="block text-xs font-medium mb-1">Docker Image Tag</label>
            <input
              id="s-docker-img"
              type="text"
              value={form.docker_image}
              onChange={(e) => setForm({ ...form, docker_image: e.target.value })}
              className="w-full rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5 text-sm font-mono"
            />
          </div>
        </div>

        <div className="grid sm:grid-cols-2 gap-4">
          <label className="flex items-center gap-2 text-xs">
            <input
              type="checkbox"
              checked={form.no_model}
              onChange={(e) => setForm({ ...form, no_model: e.target.checked })}
            />
            <span>Disable ONNX semantic embedder (INTERVIEWER_NO_MODEL=1)</span>
          </label>
          <label className="flex items-center gap-2 text-xs">
            <span className="font-medium">Workers (1–8):</span>
            <input
              type="number"
              min={1}
              max={8}
              value={form.workers}
              onChange={(e) => setForm({ ...form, workers: Number(e.target.value) })}
              className="w-20 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2 py-1"
            />
          </label>
        </div>

        <div className="pt-2 border-t border-slate-200 dark:border-slate-800 space-y-2 text-xs">
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={form.lan_enabled}
              onChange={(e) => setForm({ ...form, lan_enabled: e.target.checked })}
            />
            <span>Allow token-authenticated Candidate Portal access from LAN devices</span>
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={form.ollama_enabled}
              onChange={(e) => setForm({ ...form, ollama_enabled: e.target.checked })}
            />
            <span>Enable optional local Ollama simulated candidate driver (off by default, never scores)</span>
          </label>
          {form.ollama_enabled && (
            <input
              type="text"
              value={form.ollama_model}
              onChange={(e) => setForm({ ...form, ollama_model: e.target.value })}
              placeholder="Ollama model (e.g. qwen2.5:3b)"
              className="rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1 font-mono"
            />
          )}
        </div>

        <div className="pt-2 border-t border-slate-200 dark:border-slate-800 text-xs font-mono text-slate-500">
          App v{healthMeta?.app_version} • Engine v{healthMeta?.engine_version || "ready"} • ONNX Hash: {healthMeta?.model_hash || "not yet loaded"}
        </div>

        <button
          type="submit"
          className="inline-flex items-center gap-1.5 rounded-md bg-indigo-600 hover:bg-indigo-700 text-white px-4 py-2 text-sm font-medium cursor-pointer"
        >
          <Save className="w-4 h-4" />
          <span>Save settings</span>
        </button>
      </form>
    </div>
  );
}
