import React, { useEffect, useState } from "react";
import { FlaskConical, Play } from "lucide-react";
import { api } from "../api";

export function LabPage() {
  const [runs, setRuns] = useState<any[]>([]);
  const [busySuite, setBusySuite] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const load = async () => {
    setRuns(await api.listLabRuns());
  };

  useEffect(() => {
    load().catch((e) => setErr(e.message));
  }, []);

  const handleRun = async (suite: "scorers" | "attacks" | "redteam") => {
    setBusySuite(suite);
    setErr(null);
    try {
      await api.runLab(suite);
      await load();
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusySuite(null);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Evaluation Lab (Read-Only Engine Suites)</h1>
        <p className="text-sm text-slate-600 dark:text-slate-400">
          Executes existing engine evaluation scripts inside <code>submission/eval/</code> without modifying any engine files.
        </p>
      </div>

      {err && (
        <div className="rounded-md bg-rose-50 dark:bg-rose-950/60 border border-rose-300 dark:border-rose-800 p-3 text-sm text-rose-800 dark:text-rose-200">
          {err}
        </div>
      )}

      <div className="grid sm:grid-cols-3 gap-4">
        {[
          { id: "scorers" as const, title: "Persona Matrix (scorers.py)", desc: "Runs 108-interview A-I persona & authorship calibration matrix." },
          { id: "attacks" as const, title: "Fairness & Attacks (attacks.py)", desc: "Tests counterfactual fairness, prompt injection isolation, and edge cases." },
          { id: "redteam" as const, title: "Red Team Simulator (redteam.py)", desc: "Evaluates full_repo, readme_only, and ladder settings." },
        ].map((s) => (
          <div key={s.id} className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 flex flex-col justify-between gap-3">
            <div>
              <div className="flex items-center gap-2 font-semibold text-sm">
                <FlaskConical className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
                <span>{s.title}</span>
              </div>
              <p className="text-xs text-slate-600 dark:text-slate-400 mt-1">{s.desc}</p>
            </div>
            <button
              type="button"
              disabled={busySuite !== null}
              onClick={() => handleRun(s.id)}
              className="inline-flex items-center justify-center gap-1.5 rounded bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white px-3 py-1.5 text-xs font-medium cursor-pointer"
            >
              <Play className="w-3.5 h-3.5" />
              <span>{busySuite === s.id ? "Running suite..." : "Run suite"}</span>
            </button>
          </div>
        ))}
      </div>

      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-3">
        <h2 className="text-base font-semibold">Saved Evaluation Metrics ({runs.length})</h2>
        {runs.length === 0 ? (
          <p className="text-xs text-slate-500">No lab runs saved yet.</p>
        ) : (
          <div className="space-y-3">
            {runs.map((r) => (
              <div key={r.id} className="rounded border border-slate-200 dark:border-slate-800 p-3 text-xs space-y-1.5">
                <div className="flex justify-between font-mono font-semibold">
                  <span>{r.suite_name}</span>
                  <span>{r.metrics?.elapsed_s}s</span>
                </div>
                <pre className="rounded bg-slate-50 dark:bg-slate-950 p-2 overflow-x-auto max-h-48 text-[11px] font-mono">
                  {JSON.stringify(r.metrics, null, 2)}
                </pre>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
