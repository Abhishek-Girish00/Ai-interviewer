import React, { useEffect, useState } from "react";
import { ShieldAlert, Download, Printer } from "lucide-react";
import { api } from "../api/client";
import { EvidenceChipButton, type EvidenceTarget } from "../components/EvidenceViewer";

export function ReportView({
  interviewId,
  onOpenEvidence,
  onBack,
}: {
  interviewId: string;
  onOpenEvidence: (target: EvidenceTarget) => void;
  onBack: () => void;
}) {
  const [data, setData] = useState<any>(null);
  const [heuristicFilter, setHeuristicFilter] = useState("");
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api.getInterview(interviewId)
      .then(async (res) => {
        const iv = res.interview || res;
        let rep = res.report?.report || res.report;
        if (!rep) {
          const rRes = await api.report(interviewId);
          rep = rRes.report;
        }
        setData({ interview: iv, report: rep });
      })
      .catch((e) => setErr(e.message));
  }, [interviewId]);

  if (err) return <div role="alert" className="rounded border border-rose-300 bg-rose-50 p-4 text-sm text-rose-800">{err}</div>;
  if (!data) return <div className="p-6 text-sm text-slate-500">Loading report...</div>;

  const { interview, report } = data;
  const heuristics = (report.heuristics || []).filter((h: any) =>
    `${h.name} ${JSON.stringify(h.value)} ${h.note || ""}`.toLowerCase().includes(heuristicFilter.toLowerCase())
  );
  const trustFindings = report.trust_findings || [];

  const downloadJson = () => {
    const blob = new Blob([JSON.stringify(report, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `report-${interviewId}.json`;
    a.click();
  };

  return (
    <div className="space-y-5">
      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-1">
          <button type="button" onClick={onBack} className="text-xs text-indigo-600 dark:text-indigo-400 hover:underline">&larr; Back</button>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-xl font-semibold">Interview Report</h1>
            <span className="rounded border px-2.5 py-0.5 text-sm font-semibold">{report.verdict}</span>
            {interview.simulated_flag && (
              <span className="rounded bg-purple-100 dark:bg-purple-950 text-purple-800 dark:text-purple-200 px-2 py-0.5 text-xs font-mono">
                SIMULATED
              </span>
            )}
          </div>
          <p className="text-xs font-mono text-slate-500">{interview.interview_id} • mode={interview.mode}</p>
        </div>

        <div className="flex flex-wrap gap-2 text-xs">
          <button type="button" onClick={downloadJson} className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1.5">
            <Download className="w-3.5 h-3.5" /> JSON
          </button>
          <a href={`/api/exports/${encodeURIComponent(interview.batch_id)}?format=csv`} download={`batch-${interview.batch_id}.csv`} className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1.5">
            <Download className="w-3.5 h-3.5" /> CSV
          </a>
          <a href={`/api/exports/${encodeURIComponent(interview.batch_id)}?format=md`} download={`batch-${interview.batch_id}.md`} className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1.5">
            <Download className="w-3.5 h-3.5" /> Markdown
          </a>
          <button type="button" onClick={() => window.print()} className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1.5">
            <Printer className="w-3.5 h-3.5" /> Print / PDF
          </button>
        </div>
      </div>

      {trustFindings.length > 0 && (
        <div className="rounded-lg border border-amber-400 dark:border-amber-700 bg-amber-50 dark:bg-amber-950/60 p-4 space-y-1">
          <div className="flex items-center gap-2 font-semibold text-sm text-amber-900 dark:text-amber-100">
            <ShieldAlert className="w-4 h-4" /> Trust Findings (Excluded from scoring)
          </div>
          <ul className="list-disc pl-5 text-xs text-amber-900 dark:text-amber-200">
            {trustFindings.map((tf: string, i: number) => <li key={i}>{tf}</li>)}
          </ul>
        </div>
      )}

      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-2">
        <h2 className="text-base font-semibold">Engine Summary</h2>
        <p className="text-sm leading-relaxed whitespace-pre-wrap">{report.summary}</p>
      </div>

      <div className="grid lg:grid-cols-2 gap-4">
        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-3">
          <h2 className="text-base font-semibold">Skills</h2>
          {Object.entries(report.skills || {}).map(([name, info]: [string, any]) => (
            <div key={name} className="rounded border border-slate-200 dark:border-slate-800 p-3 space-y-1.5 text-xs">
              <div className="flex justify-between font-semibold">
                <span className="capitalize">{name.replace("_", " ")}</span>
                <span className="font-mono">{info.level != null ? `Level ${info.level}` : "Not established"}</span>
              </div>
              <div className="flex flex-wrap gap-1">
                {(info.evidence || []).map((ev: any, j: number) => (
                  <EvidenceChipButton key={j} ev={ev} candidateId={interview.candidate_id} jobId={interview.job_id} interviewId={interview.interview_id} onOpen={onOpenEvidence} />
                ))}
              </div>
            </div>
          ))}
        </div>

        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-3">
          <h2 className="text-base font-semibold">Projects</h2>
          {(report.projects || []).map((p: any, i: number) => (
            <div key={i} className="rounded border border-slate-200 dark:border-slate-800 p-3 space-y-1 text-xs">
              <div className="flex justify-between font-semibold">
                <span>{p.name} ({p.repo})</span>
                <span>{p.verdict}</span>
              </div>
              <div className="flex flex-wrap gap-1">
                {(p.evidence || []).map((ev: any, j: number) => (
                  <EvidenceChipButton key={j} ev={ev} candidateId={interview.candidate_id} jobId={interview.job_id} interviewId={interview.interview_id} onOpen={onOpenEvidence} />
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-3">
        <h2 className="text-base font-semibold">Job Fit</h2>
        <table className="w-full text-xs text-left border-collapse">
          <thead><tr className="border-b border-slate-200 dark:border-slate-800 text-slate-500"><th className="py-2 pr-3">Requirement</th><th className="py-2 pr-3">Level</th><th className="py-2">Evidence</th></tr></thead>
          <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
            {(report.job_fit || []).map((jf: any, i: number) => (
              <tr key={i}>
                <td className="py-2 pr-3">{jf.requirement}</td>
                <td className="py-2 pr-3 font-mono whitespace-nowrap">{jf.level != null ? `Level ${jf.level}` : "Not established"}</td>
                <td className="py-2"><div className="flex flex-wrap gap-1">{(jf.evidence || []).map((ev: any, j: number) => <EvidenceChipButton key={j} ev={ev} candidateId={interview.candidate_id} jobId={interview.job_id} interviewId={interview.interview_id} onOpen={onOpenEvidence} />)}</div></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-3">
        <div className="flex justify-between items-center gap-2">
          <h2 className="text-base font-semibold">Heuristics ({heuristics.length})</h2>
          <input type="search" aria-label="Filter heuristics" value={heuristicFilter} onChange={(e) => setHeuristicFilter(e.target.value)} placeholder="Filter..." className="rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2 py-1 text-xs" />
        </div>
        <div tabIndex={0} role="region" aria-label="Heuristics table" className="overflow-x-auto max-h-72 overflow-y-auto">
          <table className="w-full text-xs text-left font-mono">
            <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
              {heuristics.map((h: any, i: number) => (
                <tr key={i}>
                  <td className="py-1.5 pr-3">{h.name}</td>
                  <td className="py-1.5 pr-3">{typeof h.value === "object" ? JSON.stringify(h.value) : String(h.value)}</td>
                  <td className="py-1.5 font-sans text-slate-600 dark:text-slate-400">{h.note || h.interpretation || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
