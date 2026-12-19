import React, { useEffect, useState } from "react";
import { Upload, Play, Pause, RotateCcw, Download, Link2, AlertTriangle, BarChart3 } from "lucide-react";
import { api, type JobSummary } from "../api/client";

export function BatchesPage({
  onOpenCandidate,
  onStartInterview,
  onOpenRanking,
}: {
  onOpenCandidate: (candidateId: string, jobId?: string | null) => void;
  onStartInterview: (candidateId: string, mode: "copilot" | "ai_only") => void;
  onOpenRanking: (batchId: string, jobId?: string | null) => void;
}) {
  const [jobs, setJobs] = useState<JobSummary[]>([]);
  const [batches, setBatches] = useState<any[]>([]);
  const [selectedBatchId, setSelectedBatchId] = useState<string>("");
  const [batchDetail, setBatchDetail] = useState<any>(null);
  const [candidates, setCandidates] = useState<any[]>([]);
  const [priority, setPriority] = useState<any[]>([]);
  const [observations, setObservations] = useState<any[]>([]);
  const [jobId, setJobId] = useState("backend_python_junior");
  const [autoAssign, setAutoAssign] = useState(false);
  const [mode, setMode] = useState<"copilot" | "ai_only">("copilot");
  const [files, setFiles] = useState<File[]>([]);
  const [filterState, setFilterState] = useState("");
  const [bulkLinks, setBulkLinks] = useState<any[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadMeta = async () => {
    const [jRes, bRes] = await Promise.all([api.listJobs(), api.listBatches()]);
    const jList = Array.isArray(jRes) ? jRes : jRes.jobs || [];
    setJobs(jList);
    if (jList.length > 0 && !jList.some((j) => j.job_id === jobId)) setJobId(jList[0].job_id);
    const bList = bRes.batches || [];
    setBatches(bList);
    if (bList.length > 0 && !selectedBatchId) setSelectedBatchId(bList[0].batch_id);
  };

  const loadBatch = async (bid: string) => {
    if (!bid) return;
    const det = await api.getBatch(bid);
    const [cRes, pRes] = await Promise.all([
      api.listBatchCandidates(bid),
      api.getBatchPriority(bid).catch(() => ({ entries: [] })),
    ]);
    setBatchDetail(det);
    setCandidates(cRes.candidates || []);
    setPriority(pRes.entries || []);
    if (["completed", "failed", "cancelled"].includes(det.status)) {
      api.getBatchObservations(bid).then((o) => setObservations(o.observations || [])).catch(() => {});
    }
    return det;
  };

  useEffect(() => {
    loadMeta().catch((e) => setErr(e.message));
  }, []);

  useEffect(() => {
    if (!selectedBatchId) return;
    let active = true;
    const poll = async () => {
      if (!active) return;
      try {
        const det = await loadBatch(selectedBatchId);
        if (det && ["completed", "failed", "cancelled"].includes(det.status)) {
          await loadBatch(selectedBatchId);
          clearInterval(timer);
        }
      } catch (e: any) {
        if (active) setErr(e.message);
      }
    };
    const timer = setInterval(poll, 1000);
    poll();
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [selectedBatchId]);

  const handleCreateAndStart = async () => {
    if (files.length === 0) {
      setErr("Drop or select at least one resume file, folder, or zip archive.");
      return;
    }
    setBusy(true);
    setErr(null);
    setNotice(null);
    try {
      const created = await api.createBatch({
        job_id: autoAssign ? null : jobId,
        auto_assign: autoAssign,
        mode,
      });
      const bid = created.batch_id;
      const relPaths = files.map((f: any) => f.webkitRelativePath || f.name);
      await api.uploadBatchFiles(bid, files, relPaths);
      await api.startBatch(bid);
      setFiles([]);
      setSelectedBatchId(bid);
      setNotice(`Batch ${bid} started.`);
      await loadMeta();
      await loadBatch(bid);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleBulkLinks = async () => {
    if (!selectedBatchId) return;
    try {
      const res = await api.createBulkLinks(selectedBatchId, { top_k: 3, mode: "ai_only", ttl_hours: 72 });
      setBulkLinks(res.links || []);
      setNotice(`Generated ${(res.links || []).length} candidate portal link(s).`);
    } catch (e: any) {
      setErr(e.message);
    }
  };

  const prioByCid = new Map(priority.map((p) => [p.candidate_id, p]));
  const displayed = candidates.filter((c) => !filterState || c.state === filterState);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">Batches &amp; Interview Priority</h1>
          <p className="text-sm text-slate-600 dark:text-slate-400">
            Drop resumes (files, folders, or ZIP archives), pick a job description, press Start, and inspect the evidence-linked priority list.
          </p>
        </div>
        {selectedBatchId && (
          <button
            type="button"
            onClick={() => onOpenRanking(selectedBatchId, batchDetail?.job_id)}
            className="inline-flex items-center gap-1.5 rounded border border-indigo-300 dark:border-indigo-700 px-3 py-1.5 text-sm font-medium text-indigo-700 dark:text-indigo-300"
          >
            <BarChart3 className="w-4 h-4" />
            <span>Final ranking &amp; combined view</span>
          </button>
        )}
      </div>

      {err && <div role="alert" className="rounded-md border border-rose-300 dark:border-rose-800 bg-rose-50 dark:bg-rose-950/60 p-3 text-sm text-rose-800 dark:text-rose-200">{err}</div>}
      {notice && <div className="rounded-md border border-emerald-300 dark:border-emerald-800 bg-emerald-50 dark:bg-emerald-950/60 p-3 text-sm text-emerald-800 dark:text-emerald-200">{notice}</div>}

      {/* Upload & Launch Panel */}
      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-4">
        <div
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            setFiles(Array.from(e.dataTransfer.files));
          }}
          className="rounded-lg border-2 border-dashed border-slate-300 dark:border-slate-700 p-6 text-center space-y-2"
        >
          <Upload className="w-6 h-6 mx-auto text-slate-400" />
          <div className="text-sm font-medium">Drop resume PDFs, text files, or ZIP bundle here</div>
          <label className="inline-block rounded border border-slate-300 dark:border-slate-700 px-3 py-1.5 text-xs font-medium cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-800">
            <span>Browse files / ZIP</span>
            <input
              type="file"
              multiple
              accept=".pdf,.txt,.md,.zip"
              className="sr-only"
              onChange={(e) => setFiles(Array.from(e.target.files || []))}
            />
          </label>
          {files.length > 0 && (
            <div className="text-xs font-mono text-indigo-700 dark:text-indigo-300">
              {files.length} file(s) selected ({files.map((f) => f.name).slice(0, 4).join(", ")})
            </div>
          )}
        </div>

        <div className="grid grid-cols-1 md:grid-cols-4 gap-3 items-end">
          <div className="md:col-span-2">
            <label htmlFor="batch-job" className="block text-xs font-medium mb-1">Job description</label>
            <select
              id="batch-job"
              disabled={autoAssign}
              value={jobId}
              onChange={(e) => setJobId(e.target.value)}
              className="w-full rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2 text-sm disabled:opacity-50"
            >
              {jobs.map((j) => (
                <option key={j.job_id} value={j.job_id}>{j.title}</option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="batch-mode" className="block text-xs font-medium mb-1">Default mode</label>
            <select
              id="batch-mode"
              value={mode}
              onChange={(e) => setMode(e.target.value as any)}
              className="w-full rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2 text-sm"
            >
              <option value="copilot">Copilot</option>
              <option value="ai_only">AI-only</option>
            </select>
          </div>
          <button
            type="button"
            disabled={busy || files.length === 0}
            onClick={handleCreateAndStart}
            className="inline-flex items-center justify-center gap-1.5 rounded bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white px-4 py-2 text-sm font-medium"
          >
            <Play className="w-4 h-4" />
            <span>{busy ? "Starting..." : "Start"}</span>
          </button>
        </div>

        <label className="inline-flex items-center gap-2 text-xs">
          <input type="checkbox" checked={autoAssign} onChange={(e) => setAutoAssign(e.target.checked)} />
          <span>Auto-assign best matching library job per resume</span>
        </label>
      </div>

      {/* Batch selector & live table */}
      {batches.length > 0 && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <label htmlFor="pick-batch" className="text-xs font-medium">Batch:</label>
              <select
                id="pick-batch"
                value={selectedBatchId}
                onChange={(e) => setSelectedBatchId(e.target.value)}
                className="rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5 text-xs font-mono"
              >
                {batches.map((b) => (
                  <option key={b.batch_id} value={b.batch_id}>
                    {b.batch_id} ({b.status})
                  </option>
                ))}
              </select>
              <select
                aria-label="Filter candidates by state"
                value={filterState}
                onChange={(e) => setFilterState(e.target.value)}
                className="rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2 py-1.5 text-xs"
              >
                <option value="">All states</option>
                <option value="Screened">Screened</option>
                <option value="Prepared">Prepared</option>
                <option value="Failed">Failed</option>
                <option value="Interviewing">Interviewing</option>
                <option value="Reported">Reported</option>
              </select>
            </div>

            {selectedBatchId && (
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <button type="button" onClick={() => api.pauseBatch(selectedBatchId).then(() => loadBatch(selectedBatchId))} className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1">
                  <Pause className="w-3.5 h-3.5" /> Pause
                </button>
                <button type="button" onClick={() => api.retryFailed(selectedBatchId).then(() => loadBatch(selectedBatchId))} className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1">
                  <RotateCcw className="w-3.5 h-3.5" /> Retry failed
                </button>
                <button type="button" onClick={handleBulkLinks} className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1">
                  <Link2 className="w-3.5 h-3.5" /> Candidate links (top 3)
                </button>
                <a href={`/api/exports/${encodeURIComponent(selectedBatchId)}?format=csv`} download={`${selectedBatchId}.csv`} className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1">
                  <Download className="w-3.5 h-3.5" /> CSV
                </a>
                <a href={`/api/exports/${encodeURIComponent(selectedBatchId)}?format=json`} download={`${selectedBatchId}.json`} className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1">
                  <Download className="w-3.5 h-3.5" /> JSON
                </a>
              </div>
            )}
          </div>

          {observations.length > 0 && (
            <div className="rounded-md border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-900/60 p-3 text-xs space-y-1">
              <div className="font-semibold">Neutral Batch Observations ({observations.length})</div>
              {observations.map((ob, i) => (
                <div key={i} className="text-slate-600 dark:text-slate-400">{ob.statement || JSON.stringify(ob)}</div>
              ))}
            </div>
          )}

          {bulkLinks.length > 0 && (
            <div className="rounded-md border border-indigo-200 dark:border-indigo-800 bg-indigo-50/40 dark:bg-indigo-950/30 p-3 text-xs space-y-1 font-mono">
              {bulkLinks.map((lk, i) => (
                <div key={i}>{lk.candidate_label}: {lk.portal_url || lk.token}</div>
              ))}
            </div>
          )}

          <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-x-auto">
            <table className="w-full text-sm text-left border-collapse">
              <thead>
                <tr className="bg-slate-50 dark:bg-slate-800/60 border-b border-slate-200 dark:border-slate-800 text-xs uppercase text-slate-500">
                  <th className="px-4 py-2.5">Candidate</th>
                  <th className="px-4 py-2.5">State</th>
                  <th className="px-4 py-2.5">Priority Interval</th>
                  <th className="px-4 py-2.5">Verification Chips</th>
                  <th className="px-4 py-2.5">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                {displayed.map((c) => {
                  const p = prioByCid.get(c.candidate_id) || c.priority;
                  return (
                    <tr key={c.candidate_id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                      <td className="px-4 py-3 font-medium">
                        <div>{c.candidate_label}</div>
                        <div className="text-[11px] font-mono text-slate-500">{c.candidate_id}</div>
                      </td>
                      <td className="px-4 py-3 font-mono text-xs">{c.state}</td>
                      <td className="px-4 py-3 font-mono text-xs">
                        {p ? `${Number(p.midpoint).toFixed(1)} [${Number(p.score_lower).toFixed(1)}, ${Number(p.score_upper).toFixed(1)}]` : "—"}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap gap-1">
                          {(p?.verification_chips || []).map((ch: any, ci: number) => {
                            const label = typeof ch === "string" ? ch : ch.label || ch.code;
                            const detail = typeof ch === "string" ? ch : ch.detail || ch.label;
                            return (
                              <span key={ch.code || ci} title={detail} className="inline-flex items-center gap-1 rounded bg-amber-100 dark:bg-amber-950 text-amber-900 dark:text-amber-200 px-1.5 py-0.5 text-[10px] font-mono">
                                <AlertTriangle className="w-3 h-3" /> {label}
                              </span>
                            );
                          })}
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap gap-1.5 text-xs">
                          <button
                            type="button"
                            onClick={() => onOpenCandidate(c.candidate_id, batchDetail?.job_id)}
                            className="rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1 hover:bg-slate-100 dark:hover:bg-slate-800"
                          >
                            Inspect
                          </button>
                          <button
                            type="button"
                            onClick={() => onStartInterview(c.candidate_id, "copilot")}
                            className="rounded bg-indigo-600 text-white px-2.5 py-1 hover:bg-indigo-700"
                          >
                            Interview
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
