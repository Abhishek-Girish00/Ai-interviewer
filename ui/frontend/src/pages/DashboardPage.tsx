import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { PlusCircle, BarChart3, Download, Settings, Trash2, Play, FileCheck, History } from "lucide-react";
import { api } from "../api";
import type { Interview, Job, Candidate, Settings as SettingsType } from "../types";

export function DashboardPage({ settings }: { settings: SettingsType | null }) {
  const [interviews, setInterviews] = useState<Interview[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [filterJob, setFilterJob] = useState("");
  const [filterMode, setFilterMode] = useState("");
  const [filterStatus, setFilterStatus] = useState("");
  const [filterVerdict, setFilterVerdict] = useState("");
  const [loading, setLoading] = useState(true);
  const [busyMsg, setBusyMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const loadAll = async () => {
    setLoading(true);
    try {
      const [ivs, jbs, cnds] = await Promise.all([
        api.listInterviews({ job_id: filterJob, mode: filterMode, status: filterStatus, verdict: filterVerdict }),
        api.listJobs(),
        api.listCandidates(),
      ]);
      setInterviews(ivs);
      setJobs(jbs);
      setCandidates(cnds);
      setErr(null);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, [filterJob, filterMode, filterStatus, filterVerdict]);

  const handleSeed = async () => {
    setBusyMsg("Loading 6 starter-kit sample candidates...");
    setErr(null);
    try {
      const res = await api.seed();
      setBusyMsg(`Loaded ${res.seeded_candidates} new sample candidates and ${res.created_jobs} jobs.`);
      await loadAll();
    } catch (e: any) {
      setErr(e.message);
      setBusyMsg(null);
    }
  };

  const handleDeleteCandidate = async (candidateId: string, label: string) => {
    if (!window.confirm(`Delete all uploads, workspaces, and interviews for ${label}?`)) return;
    try {
      await api.deleteCandidate(candidateId);
      await loadAll();
    } catch (e: any) {
      setErr(e.message);
    }
  };

  const verdictColor = (v?: string | null) => {
    if (v === "Author") return "bg-emerald-100 dark:bg-emerald-950 text-emerald-800 dark:text-emerald-200 border-emerald-300 dark:border-emerald-800";
    if (v === "Not Author") return "bg-rose-100 dark:bg-rose-950 text-rose-800 dark:text-rose-200 border-rose-300 dark:border-rose-800";
    if (v === "Inconclusive") return "bg-amber-100 dark:bg-amber-950 text-amber-800 dark:text-amber-200 border-amber-300 dark:border-amber-800";
    return "bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 border-slate-300 dark:border-slate-700";
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900 dark:text-slate-100">
            Interview Workspace
          </h1>
          <p className="text-sm text-slate-600 dark:text-slate-400">
            Local, offline workspace for technical authorship interviews. All evidence traces back to uploaded source files.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Link
            to="/new"
            className="inline-flex items-center gap-1.5 rounded-md bg-indigo-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-indigo-700"
          >
            <PlusCircle className="w-4 h-4" />
            <span>New interview</span>
          </Link>
          <Link
            to="/ranking"
            className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm font-medium text-slate-800 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800"
          >
            <BarChart3 className="w-4 h-4" />
            <span>Rank candidates</span>
          </Link>
          <button
            type="button"
            onClick={handleSeed}
            className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm font-medium text-slate-800 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 cursor-pointer"
          >
            <Download className="w-4 h-4" />
            <span>Load sample candidates</span>
          </button>
          <Link
            to="/settings"
            className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm font-medium text-slate-800 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800"
          >
            <Settings className="w-4 h-4" />
            <span>Settings</span>
          </Link>
        </div>
      </div>

      {busyMsg && (
        <div className="rounded-md border border-indigo-200 dark:border-indigo-800 bg-indigo-50 dark:bg-indigo-950/60 px-4 py-2.5 text-sm text-indigo-900 dark:text-indigo-200">
          {busyMsg}
        </div>
      )}
      {err && (
        <div className="rounded-md border border-rose-300 dark:border-rose-800 bg-rose-50 dark:bg-rose-950/60 px-4 py-2.5 text-sm text-rose-800 dark:text-rose-200">
          {err}
        </div>
      )}

      {/* Filters */}
      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 grid grid-cols-1 sm:grid-cols-4 gap-3">
        <div>
          <label htmlFor="f-job" className="block text-xs font-medium text-slate-600 dark:text-slate-400 mb-1">
            Job
          </label>
          <select
            id="f-job"
            value={filterJob}
            onChange={(e) => setFilterJob(e.target.value)}
            className="w-full rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5 text-sm"
          >
            <option value="">All jobs</option>
            {jobs.map((j) => (
              <option key={j.id} value={j.id}>
                {j.title}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="f-mode" className="block text-xs font-medium text-slate-600 dark:text-slate-400 mb-1">
            Mode
          </label>
          <select
            id="f-mode"
            value={filterMode}
            onChange={(e) => setFilterMode(e.target.value)}
            className="w-full rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5 text-sm"
          >
            <option value="">All modes</option>
            <option value="copilot">Copilot</option>
            <option value="ai_only">AI-only</option>
          </select>
        </div>
        <div>
          <label htmlFor="f-status" className="block text-xs font-medium text-slate-600 dark:text-slate-400 mb-1">
            Status
          </label>
          <select
            id="f-status"
            value={filterStatus}
            onChange={(e) => setFilterStatus(e.target.value)}
            className="w-full rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5 text-sm"
          >
            <option value="">All statuses</option>
            <option value="created">Created</option>
            <option value="in_progress">In progress</option>
            <option value="paused">Paused</option>
            <option value="finished">Finished</option>
            <option value="failed">Failed</option>
          </select>
        </div>
        <div>
          <label htmlFor="f-verdict" className="block text-xs font-medium text-slate-600 dark:text-slate-400 mb-1">
            Verdict
          </label>
          <select
            id="f-verdict"
            value={filterVerdict}
            onChange={(e) => setFilterVerdict(e.target.value)}
            className="w-full rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5 text-sm"
          >
            <option value="">All verdicts</option>
            <option value="Author">Author</option>
            <option value="Inconclusive">Inconclusive</option>
            <option value="Not Author">Not Author</option>
          </select>
        </div>
      </div>

      {/* Interviews table */}
      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
            Interviews ({interviews.length})
          </h2>
          {settings?.blind_mode && (
            <span className="text-xs text-slate-500 dark:text-slate-400">
              Blind mode hides candidate names ({candidates.length} candidates stored)
            </span>
          )}
        </div>
        {loading ? (
          <div className="p-6 text-sm text-slate-500">Loading interviews...</div>
        ) : interviews.length === 0 ? (
          <div className="p-8 text-center space-y-3">
            <p className="text-sm text-slate-600 dark:text-slate-400">
              No interviews yet. Start a new interview or click &ldquo;Load sample candidates&rdquo; to explore the 6 built-in samples.
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left border-collapse">
              <thead>
                <tr className="bg-slate-50 dark:bg-slate-800/60 border-b border-slate-200 dark:border-slate-800 text-xs uppercase text-slate-500 dark:text-slate-400">
                  <th className="px-4 py-2.5">Candidate</th>
                  <th className="px-4 py-2.5">Job</th>
                  <th className="px-4 py-2.5">Mode</th>
                  <th className="px-4 py-2.5">Status</th>
                  <th className="px-4 py-2.5">Turns</th>
                  <th className="px-4 py-2.5">Verdict</th>
                  <th className="px-4 py-2.5">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                {interviews.map((iv) => (
                  <tr key={iv.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                    <td className="px-4 py-3 font-medium text-slate-900 dark:text-slate-100">
                      <div className="flex items-center gap-2">
                        <span>{iv.visible_name}</span>
                        {Boolean(iv.simulated) && (
                          <span className="rounded bg-purple-100 dark:bg-purple-950 text-purple-800 dark:text-purple-200 px-1.5 py-0.5 text-[11px] font-mono">
                            SIMULATED
                          </span>
                        )}
                      </div>
                      <div className="text-xs font-mono text-slate-500">{iv.id}</div>
                    </td>
                    <td className="px-4 py-3 text-slate-700 dark:text-slate-300 max-w-xs truncate">{iv.job_title}</td>
                    <td className="px-4 py-3 font-mono text-xs">{iv.mode}</td>
                    <td className="px-4 py-3 capitalize">{iv.status.replace("_", " ")}</td>
                    <td className="px-4 py-3 font-mono">{iv.question_count} / 10</td>
                    <td className="px-4 py-3">
                      {iv.verdict ? (
                        <span className={`inline-block rounded border px-2 py-0.5 text-xs font-medium ${verdictColor(iv.verdict)}`}>
                          {iv.verdict}
                        </span>
                      ) : (
                        <span className="text-xs text-slate-400">—</span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2">
                        {iv.status !== "finished" ? (
                          <Link
                            to={iv.mode === "copilot" ? `/interviews/${iv.id}/copilot` : `/interviews/${iv.id}/ai-only`}
                            className="inline-flex items-center gap-1 rounded border border-indigo-300 dark:border-indigo-700 px-2.5 py-1 text-xs font-medium text-indigo-700 dark:text-indigo-300 hover:bg-indigo-50 dark:hover:bg-indigo-950"
                          >
                            <Play className="w-3 h-3" />
                            <span>Open</span>
                          </Link>
                        ) : (
                          <>
                            <Link
                              to={`/interviews/${iv.id}/report`}
                              className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1 text-xs font-medium hover:bg-slate-100 dark:hover:bg-slate-800"
                            >
                              <FileCheck className="w-3 h-3" />
                              <span>Report</span>
                            </Link>
                            <Link
                              to={`/interviews/${iv.id}/replay`}
                              className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1 text-xs font-medium hover:bg-slate-100 dark:hover:bg-slate-800"
                            >
                              <History className="w-3 h-3" />
                              <span>Replay</span>
                            </Link>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Stored Candidates */}
      {candidates.length > 0 && (
        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden">
          <div className="px-4 py-3 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
              Prepared Candidates ({candidates.length})
            </h2>
          </div>
          <div className="divide-y divide-slate-200 dark:divide-slate-800">
            {candidates.map((c) => (
              <div key={c.id} className="px-4 py-3 flex flex-wrap items-center justify-between gap-3">
                <div>
                  <div className="font-medium text-sm text-slate-900 dark:text-slate-100">{c.visible_name}</div>
                  <div className="text-xs text-slate-500">
                    {c.uploads.length} stored files ({c.uploads.map((u) => u.kind).join(", ")})
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <Link
                    to={`/new?candidate=${encodeURIComponent(c.id)}`}
                    className="rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1 text-xs font-medium hover:bg-slate-100 dark:hover:bg-slate-800"
                  >
                    Start interview
                  </Link>
                  <button
                    type="button"
                    onClick={() => handleDeleteCandidate(c.id, c.visible_name)}
                    aria-label={`Delete data for ${c.visible_name}`}
                    className="inline-flex items-center gap-1 rounded border border-rose-300 dark:border-rose-800 px-2.5 py-1 text-xs text-rose-700 dark:text-rose-300 hover:bg-rose-50 dark:hover:bg-rose-950 cursor-pointer"
                  >
                    <Trash2 className="w-3 h-3" />
                    <span>Delete data</span>
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
