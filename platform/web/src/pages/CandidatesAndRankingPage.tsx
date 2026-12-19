import React, { useEffect, useState } from "react";
import { BarChart3, CheckCircle2, FileCheck } from "lucide-react";
import { api, type JobSummary } from "../api/client";

export function CandidatesAndRankingPage({
  onOpenReport,
  onOpenInterview,
}: {
  onOpenReport: (interviewId: string) => void;
  onOpenInterview: (interviewId: string) => void;
}) {
  const [jobs, setJobs] = useState<JobSummary[]>([]);
  const [batches, setBatches] = useState<any[]>([]);
  const [interviews, setInterviews] = useState<any[]>([]);
  const [jobId, setJobId] = useState("");
  const [batchId, setBatchId] = useState("");
  const [selectedIvs, setSelectedIvs] = useState<string[]>([]);
  const [rankingRes, setRankingRes] = useState<any>(null);
  const [combined, setCombined] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api.listJobs(), api.listBatches(), api.listInterviews()]).then(([jRes, bRes, iRes]) => {
      const jList = Array.isArray(jRes) ? jRes : jRes.jobs || [];
      setJobs(jList);
      if (jList.length > 0) setJobId(jList[0].job_id);
      const bList = bRes.batches || [];
      setBatches(bList);
      if (bList.length > 0) {
        setBatchId(bList[0].batch_id);
        if (bList[0].job_id) setJobId(bList[0].job_id);
      }
      setInterviews(iRes.interviews || []);
    }).catch((e) => setErr(e.message));
  }, []);

  useEffect(() => {
    if (!batchId) return;
    api.combinedView(batchId, jobId || undefined).then(setCombined).catch(() => {});
  }, [batchId, jobId, rankingRes]);

  const finishedForJob = interviews.filter((iv) => iv.job_id === jobId && ["reported", "completed", "ended"].includes(iv.status));

  const handleRank = async () => {
    setErr(null);
    try {
      const res = await api.runRanking({ batch_id: batchId || undefined, job_id: jobId, interview_ids: selectedIvs });
      setRankingRes(res);
    } catch (e: any) {
      setErr(e.message);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Candidates, Final Ranking &amp; Combined View</h1>
        <p className="text-sm text-slate-600 dark:text-slate-400">
          Pre-interview priority and engine post-interview final ranking are kept strictly separate without merging numbers.
        </p>
      </div>

      {err && <div role="alert" className="rounded border border-rose-300 bg-rose-50 dark:bg-rose-950/60 p-3 text-sm text-rose-800 dark:text-rose-200">{err}</div>}

      {/* Interviews list */}
      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-3">
        <h2 className="text-base font-semibold">Interviews ({interviews.length})</h2>
        {interviews.length === 0 ? (
          <p className="text-xs text-slate-500">No interviews started yet. Launch one from the Batches tab.</p>
        ) : (
          <div className="divide-y divide-slate-200 dark:divide-slate-800 text-xs">
            {interviews.map((iv) => (
              <div key={iv.interview_id} className="py-2.5 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="font-mono font-semibold">{iv.interview_id}</span> • {iv.mode} • {iv.status} • {iv.question_count}/{iv.max_questions}
                  {iv.simulated_flag && <span className="ml-2 rounded bg-purple-100 text-purple-800 px-1.5 py-0.5 font-mono">SIMULATED</span>}
                </div>
                <div className="flex gap-2">
                  <button type="button" onClick={() => onOpenInterview(iv.interview_id)} className="rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1">Open</button>
                  {["reported", "completed", "ended"].includes(iv.status) && (
                    <button type="button" onClick={() => onOpenReport(iv.interview_id)} className="inline-flex items-center gap-1 rounded bg-emerald-600 text-white px-2.5 py-1">
                      <FileCheck className="w-3.5 h-3.5" /> Report
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Final Engine Ranking */}
      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-4">
        <h2 className="text-base font-semibold">Final Ranking (Engine)</h2>
        <div className="grid sm:grid-cols-2 gap-3">
          <div>
            <label htmlFor="rank-job-select" className="block text-xs font-medium mb-1">Job description (same JD required)</label>
            <select id="rank-job-select" value={jobId} onChange={(e) => { setJobId(e.target.value); setSelectedIvs([]); }} className="w-full rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5 text-sm">
              {jobs.map((j) => <option key={j.job_id} value={j.job_id}>{j.title}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="rank-batch-select" className="block text-xs font-medium mb-1">Batch</label>
            <select id="rank-batch-select" value={batchId} onChange={(e) => setBatchId(e.target.value)} className="w-full rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5 text-sm font-mono">
              {batches.map((b) => <option key={b.batch_id} value={b.batch_id}>{b.batch_id}</option>)}
            </select>
          </div>
        </div>

        <div className="space-y-1.5 text-xs">
          <div className="flex justify-between">
            <span>Reported interviews for this JD ({finishedForJob.length})</span>
            {finishedForJob.length > 0 && (
              <button type="button" onClick={() => setSelectedIvs(finishedForJob.map((x) => x.interview_id))} className="text-indigo-600 dark:text-indigo-400">Select all</button>
            )}
          </div>
          {finishedForJob.map((iv) => (
            <label key={iv.interview_id} className="flex items-center gap-2 rounded border border-slate-200 dark:border-slate-800 p-2">
              <input
                type="checkbox"
                checked={selectedIvs.includes(iv.interview_id)}
                onChange={() => setSelectedIvs((prev) => prev.includes(iv.interview_id) ? prev.filter((x) => x !== iv.interview_id) : [...prev, iv.interview_id])}
              />
              <span className="font-mono">{iv.interview_id}</span> ({iv.mode})
            </label>
          ))}
        </div>

        <button type="button" disabled={selectedIvs.length < 2} onClick={handleRank} className="inline-flex items-center gap-1.5 rounded bg-indigo-600 disabled:opacity-50 text-white px-4 py-2 text-sm font-medium">
          <BarChart3 className="w-4 h-4" /> Rank selected ({selectedIvs.length})
        </button>

        {rankingRes && (
          <div className="space-y-2 pt-2 border-t border-slate-200 dark:border-slate-800">
            {rankingRes.ranking?.reproducible && (
              <div className="inline-flex items-center gap-1 rounded bg-emerald-100 dark:bg-emerald-950 text-emerald-800 dark:text-emerald-200 px-2.5 py-1 text-xs font-medium">
                <CheckCircle2 className="w-3.5 h-3.5" /> Reproducibility check passed (shuffled order identical)
              </div>
            )}
            {(rankingRes.ranking?.ranking || []).map((entry: any, i: number) => (
              <div key={entry.candidate_id || entry.candidate || i} className="rounded border border-slate-200 dark:border-slate-800 p-2.5 text-xs">
                <div className="font-semibold">#{entry.rank ?? i + 1} <span className="font-mono">{entry.candidate_label || entry.candidate_id || entry.candidate}</span></div>
                <div className="text-slate-600 dark:text-slate-400">{entry.reason}</div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Combined view (strictly separated) */}
      {combined && (
        <div className="grid lg:grid-cols-2 gap-4">
          <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-2 text-xs">
            <h3 className="font-semibold text-sm">Interviewed (final order)</h3>
            {(combined.interviewed_final_order || []).length === 0 ? (
              <p className="text-slate-500">None ranked yet.</p>
            ) : (
              (combined.interviewed_final_order || []).map((r: any, i: number) => (
                <div key={i} className="border-t border-slate-100 dark:border-slate-800 pt-1.5">
                  <strong>#{i + 1} {r.candidate_label || r.candidate}</strong> — {r.reason}
                </div>
              ))
            )}
          </div>
          <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-2 text-xs">
            <h3 className="font-semibold text-sm">Awaiting interview (priority order)</h3>
            {(combined.awaiting_interview_priority_order || []).length === 0 ? (
              <p className="text-slate-500">All candidates interviewed.</p>
            ) : (
              (combined.awaiting_interview_priority_order || []).map((p: any, i: number) => (
                <div key={i} className="border-t border-slate-100 dark:border-slate-800 pt-1.5">
                  <strong>#{i + 1} {p.candidate_label}</strong> — interval [{Number(p.score_lower).toFixed(1)}, {Number(p.score_upper).toFixed(1)}]
                </div>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
}
