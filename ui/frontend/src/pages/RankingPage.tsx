import React, { useEffect, useState } from "react";
import { CheckCircle2, Info, BarChart3, Download, GitCompare } from "lucide-react";
import { api } from "../api";
import type { Interview, Job } from "../types";

export function RankingPage() {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [interviews, setInterviews] = useState<Interview[]>([]);
  const [selectedJobId, setSelectedJobId] = useState("");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [result, setResult] = useState<any>(null);
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    Promise.all([api.listJobs(), api.listInterviews()]).then(([jbs, ivs]) => {
      setJobs(jbs);
      setInterviews(ivs.filter((i) => i.status === "finished"));
      if (jbs.length > 0) {
        const shared = jbs.find((j) => j.id === "job_ranking_shared") || jbs[0];
        setSelectedJobId(shared.id);
      }
    });
  }, []);

  const eligible = interviews.filter((i) => i.job_id === selectedJobId);

  const toggleId = (id: string) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const handleRank = async () => {
    setBusy(true);
    setErr(null);
    try {
      const res = await api.rank(selectedJobId, selectedIds);
      setResult(res);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const compareInterviews = interviews.filter((i) => compareIds.includes(i.id));

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Rank Candidates</h1>
        <p className="text-sm text-slate-600 dark:text-slate-400">
          Compares finalized reports against one exact job description using the stateless engine ranker and runs a shuffled reproducibility check.
        </p>
      </div>

      <div className="rounded-md bg-sky-50 dark:bg-sky-950/60 border border-sky-200 dark:border-sky-800 px-4 py-3 text-xs text-sky-900 dark:text-sky-200 flex items-start gap-2">
        <Info className="w-4 h-4 shrink-0 mt-0.5" />
        <span>
          <strong>Interpreting verdicts:</strong> <code>Inconclusive</code> means insufficient evidence (not <code>Not Author</code>). Overlapping score intervals are flagged by the engine when relative order is uncertain.
        </span>
      </div>

      {err && (
        <div className="rounded-md border border-rose-300 dark:border-rose-800 bg-rose-50 dark:bg-rose-950/60 p-3 text-sm text-rose-800 dark:text-rose-200">
          {err}
        </div>
      )}

      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-4">
        <div>
          <label htmlFor="rank-job" className="block text-sm font-medium mb-1">
            Job Description (all ranked interviews must match this exact JD)
          </label>
          <select
            id="rank-job"
            value={selectedJobId}
            onChange={(e) => {
              setSelectedJobId(e.target.value);
              setSelectedIds([]);
              setResult(null);
            }}
            className="w-full rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2 text-sm"
          >
            {jobs.map((j) => (
              <option key={j.id} value={j.id}>
                {j.title}
              </option>
            ))}
          </select>
        </div>

        <div className="space-y-2">
          <div className="flex items-center justify-between text-xs font-medium text-slate-600 dark:text-slate-400">
            <span>Finished interviews for this job ({eligible.length})</span>
            {eligible.length > 0 && (
              <button
                type="button"
                onClick={() => setSelectedIds(eligible.map((e) => e.id))}
                className="text-indigo-600 dark:text-indigo-400 cursor-pointer"
              >
                Select all
              </button>
            )}
          </div>
          {eligible.length === 0 ? (
            <p className="text-xs text-slate-500">No finished interviews found for this job description yet.</p>
          ) : (
            <div className="grid sm:grid-cols-2 gap-2">
              {eligible.map((iv) => (
                <label
                  key={iv.id}
                  className="flex items-center gap-2.5 rounded border border-slate-200 dark:border-slate-800 p-2.5 text-xs cursor-pointer"
                >
                  <input
                    type="checkbox"
                    checked={selectedIds.includes(iv.id)}
                    onChange={() => toggleId(iv.id)}
                  />
                  <div className="flex-1">
                    <div className="font-semibold">{iv.visible_name} {iv.simulated ? "(SIMULATED)" : ""}</div>
                    <div className="font-mono text-slate-500">{iv.id} • Verdict: {iv.verdict}</div>
                  </div>
                </label>
              ))}
            </div>
          )}
        </div>

        <button
          type="button"
          disabled={busy || selectedIds.length < 2}
          onClick={handleRank}
          className="inline-flex items-center gap-1.5 rounded-md bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white px-4 py-2 text-sm font-medium cursor-pointer"
        >
          <BarChart3 className="w-4 h-4" />
          <span>{busy ? "Ranking..." : `Rank selected (${selectedIds.length})`}</span>
        </button>
      </div>

      {result && (
        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <h2 className="text-base font-semibold">Ranked Results</h2>
              {result.reproducible_ok && (
                <span className="inline-flex items-center gap-1 rounded bg-emerald-100 dark:bg-emerald-950 text-emerald-800 dark:text-emerald-200 px-2 py-0.5 text-xs font-medium">
                  <CheckCircle2 className="w-3.5 h-3.5" />
                  <span>Reproducibility check passed (shuffled order identical)</span>
                </span>
              )}
            </div>
            <div className="flex items-center gap-2 text-xs">
              <a
                href={`/api/rankings/${result.id}/export?format=json`}
                download={`ranking-${result.id}.json`}
                className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1"
              >
                <Download className="w-3.5 h-3.5" />
                <span>JSON</span>
              </a>
              <a
                href={`/api/rankings/${result.id}/export?format=csv`}
                download={`ranking-${result.id}.csv`}
                className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1"
              >
                <Download className="w-3.5 h-3.5" />
                <span>CSV</span>
              </a>
            </div>
          </div>

          <div className="space-y-2">
            {(result.ranking?.ranking || []).map((item: any, idx: number) => {
              const meta = result.meta_by_id?.[item.candidate] || {};
              return (
                <div key={item.candidate} className="rounded border border-slate-200 dark:border-slate-800 p-3 flex flex-wrap items-start justify-between gap-3">
                  <div className="space-y-1 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="font-mono font-bold text-indigo-700 dark:text-indigo-300">#{idx + 1}</span>
                      <span className="font-semibold text-sm">{meta.label || item.candidate}</span>
                      <span className="text-xs font-mono rounded bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5">
                        {meta.verdict}
                      </span>
                    </div>
                    <p className="text-xs text-slate-700 dark:text-slate-300">{item.reason}</p>
                  </div>
                  <button
                    type="button"
                    onClick={() =>
                      setCompareIds((prev) =>
                        prev.includes(item.candidate) ? prev.filter((x) => x !== item.candidate) : [...prev.slice(-1), item.candidate]
                      )
                    }
                    className={`inline-flex items-center gap-1 rounded border px-2 py-1 text-xs cursor-pointer ${
                      compareIds.includes(item.candidate) ? "border-indigo-600 bg-indigo-50 dark:bg-indigo-950" : "border-slate-300 dark:border-slate-700"
                    }`}
                  >
                    <GitCompare className="w-3.5 h-3.5" />
                    <span>Compare</span>
                  </button>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {compareInterviews.length === 2 && (
        <div className="rounded-lg border border-indigo-300 dark:border-indigo-800 bg-white dark:bg-slate-900 p-5 space-y-3">
          <h3 className="text-sm font-semibold">Side-by-Side Comparison</h3>
          <div className="grid sm:grid-cols-2 gap-4">
            {compareInterviews.map((iv) => (
              <div key={iv.id} className="rounded border border-slate-200 dark:border-slate-800 p-3 space-y-2 text-xs">
                <div className="font-semibold text-sm">{iv.visible_name} ({iv.verdict})</div>
                <p className="text-slate-600 dark:text-slate-400">{iv.report?.summary}</p>
                <div className="font-mono">
                  Skills: {Object.entries(iv.report?.skills || {}).map(([k, v]) => `${k}=${v.level ?? "null"}`).join(", ")}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
