import React, { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { AlertTriangle, ShieldAlert, Download, History, Printer } from "lucide-react";
import { api } from "../api";
import { EvidenceChip } from "../components/EvidenceDrawer";
import type { EvidenceRef, Interview } from "../types";

const LEVEL_LABELS: Record<number, string> = {
  1: "1 — Basic recall / surface concept",
  2: "2 — Mechanism & data-flow understanding",
  3: "3 — Modification & edge-case reasoning",
  4: "4 — Trade-offs & deep architectural mastery",
};

export function ReportPage({
  onOpenEvidence,
}: {
  onOpenEvidence: (interviewId: string, ev: EvidenceRef) => void;
}) {
  const { id } = useParams<{ id: string }>();
  const [interview, setInterview] = useState<Interview | null>(null);
  const [heuristicFilter, setHeuristicFilter] = useState("");
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (!id) return;
    api
      .getInterview(id)
      .then(async (iv) => {
        if (!iv.report) {
          await api.report(id);
          iv = await api.getInterview(id);
        }
        setInterview(iv);
      })
      .catch((e) => setErr(e.message));
  }, [id]);

  if (err) {
    return (
      <div className="rounded-md bg-rose-50 dark:bg-rose-950/60 border border-rose-300 dark:border-rose-800 p-4 text-sm text-rose-800 dark:text-rose-200">
        {err}
      </div>
    );
  }

  if (!interview || !interview.report) {
    return <div className="p-6 text-sm text-slate-600">Loading finalized report...</div>;
  }

  const rep = interview.report;
  const trustFindings = rep.trust_findings || [];
  const heuristics = (rep.heuristics || []).filter((h) =>
    `${h.name} ${JSON.stringify(h.value)} ${h.note || ""}`.toLowerCase().includes(heuristicFilter.toLowerCase())
  );

  const verdictStyle =
    rep.verdict === "Author"
      ? "bg-emerald-100 dark:bg-emerald-950 text-emerald-900 dark:text-emerald-100 border-emerald-300 dark:border-emerald-700"
      : rep.verdict === "Not Author"
      ? "bg-rose-100 dark:bg-rose-950 text-rose-900 dark:text-rose-100 border-rose-300 dark:border-rose-700"
      : "bg-amber-100 dark:bg-amber-950 text-amber-900 dark:text-amber-100 border-amber-300 dark:border-amber-700";

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-1.5">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-xl font-semibold text-slate-900 dark:text-slate-100">{interview.visible_name}</h1>
            <span className={`rounded border px-2.5 py-0.5 text-sm font-semibold ${verdictStyle}`}>{rep.verdict}</span>
            {Boolean(interview.simulated) && (
              <span className="rounded bg-purple-100 dark:bg-purple-950 text-purple-800 dark:text-purple-200 px-2 py-0.5 text-xs font-mono">
                SIMULATED
              </span>
            )}
          </div>
          <div className="text-xs font-mono text-slate-500">
            Engine v{rep.version || interview.engine_version || "1.0"} • Model {interview.model_hash?.slice(0, 12) || "rule-fallback"} •
            Checksum {interview.replay_checksum?.slice(0, 12)}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <Link
            to={`/interviews/${interview.id}/replay`}
            className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1.5 font-medium hover:bg-slate-50 dark:hover:bg-slate-800"
          >
            <History className="w-3.5 h-3.5" />
            <span>Transcript &amp; Exact Replay</span>
          </Link>
          <a
            href={`/api/interviews/${interview.id}/export?format=json`}
            download={`report-${interview.id}.json`}
            className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1.5 font-medium hover:bg-slate-50 dark:hover:bg-slate-800"
          >
            <Download className="w-3.5 h-3.5" />
            <span>JSON</span>
          </a>
          <a
            href={`/api/interviews/${interview.id}/export?format=md`}
            download={`report-${interview.id}.md`}
            className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1.5 font-medium hover:bg-slate-50 dark:hover:bg-slate-800"
          >
            <Download className="w-3.5 h-3.5" />
            <span>Markdown</span>
          </a>
          <a
            href={`/api/interviews/${interview.id}/export?format=pdf`}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1.5 font-medium hover:bg-slate-50 dark:hover:bg-slate-800"
          >
            <Printer className="w-3.5 h-3.5" />
            <span>Printable / PDF</span>
          </a>
        </div>
      </div>

      {/* Harness validation banner if errors present */}
      {(interview.validation_errors?.length ?? 0) > 0 && (
        <div role="alert" className="rounded-lg border border-rose-400 dark:border-rose-700 bg-rose-50 dark:bg-rose-950/70 p-4 space-y-1">
          <div className="flex items-center gap-2 font-semibold text-sm text-rose-900 dark:text-rose-100">
            <AlertTriangle className="w-4 h-4" />
            <span>Starter-Kit Harness Validation Flagged Issues ({interview.validation_errors?.length})</span>
          </div>
          <ul className="list-disc pl-5 text-xs text-rose-800 dark:text-rose-200">
            {interview.validation_errors?.map((e, i) => (
              <li key={i}>{e}</li>
            ))}
          </ul>
        </div>
      )}

      {/* Trust Findings isolated panel */}
      {trustFindings.length > 0 && (
        <div className="rounded-lg border border-amber-400 dark:border-amber-700 bg-amber-50 dark:bg-amber-950/60 p-4 space-y-2">
          <div className="flex items-center gap-2 font-semibold text-sm text-amber-950 dark:text-amber-100">
            <ShieldAlert className="w-4 h-4" />
            <span>Trust Findings (Quarantined &amp; Excluded from Scoring)</span>
          </div>
          <ul className="list-disc pl-5 text-xs text-amber-900 dark:text-amber-200 space-y-1">
            {trustFindings.map((tf, idx) => (
              <li key={idx}>{tf}</li>
            ))}
          </ul>
        </div>
      )}

      {/* Summary (verbatim from engine) */}
      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-3">
        <h2 className="text-base font-semibold">Engine Summary</h2>
        <p className="text-sm text-slate-800 dark:text-slate-200 leading-relaxed whitespace-pre-wrap">{rep.summary}</p>
        {rep.evidence && rep.evidence.length > 0 && (
          <div className="flex flex-wrap gap-1.5 pt-1">
            {rep.evidence.map((ev, j) => (
              <EvidenceChip key={j} ev={ev} interviewId={interview.id} onOpen={onOpenEvidence} />
            ))}
          </div>
        )}
      </div>

      {/* Skills + Projects */}
      <div className="grid lg:grid-cols-2 gap-4">
        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-3">
          <h2 className="text-base font-semibold">Skill Levels (1–4)</h2>
          <div className="space-y-3">
            {Object.entries(rep.skills || {}).map(([name, info]) => (
              <div key={name} className="rounded border border-slate-200 dark:border-slate-800 p-3 space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium text-sm capitalize">{name.replace("_", " ")}</span>
                  <span className="text-xs font-mono rounded bg-slate-100 dark:bg-slate-800 px-2 py-0.5">
                    {info.level != null ? LEVEL_LABELS[info.level] || `Level ${info.level}` : "Not established (null)"}
                  </span>
                </div>
                <div className="flex flex-wrap gap-1">
                  {(info.evidence || []).map((ev, j) => (
                    <EvidenceChip key={j} ev={ev} interviewId={interview.id} onOpen={onOpenEvidence} />
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-3">
          <h2 className="text-base font-semibold">Projects</h2>
          <div className="space-y-3">
            {(rep.projects || []).map((proj, idx) => (
              <div key={idx} className="rounded border border-slate-200 dark:border-slate-800 p-3 space-y-1.5">
                <div className="flex items-center justify-between">
                  <span className="font-medium text-sm">{proj.name} <span className="text-xs font-mono text-slate-500">({proj.repo})</span></span>
                  <span className="text-xs font-semibold">{proj.verdict}</span>
                </div>
                <div className="flex flex-wrap gap-1">
                  {(proj.evidence || []).map((ev, j) => (
                    <EvidenceChip key={j} ev={ev} interviewId={interview.id} onOpen={onOpenEvidence} />
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Job Fit */}
      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-3">
        <h2 className="text-base font-semibold">Job Fit Coverage</h2>
        <div className="overflow-x-auto">
          <table className="w-full text-sm text-left border-collapse">
            <thead>
              <tr className="border-b border-slate-200 dark:border-slate-800 text-xs uppercase text-slate-500">
                <th className="py-2 pr-4">Requirement</th>
                <th className="py-2 pr-4">Level</th>
                <th className="py-2">Evidence</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
              {(rep.job_fit || []).map((jf, i) => (
                <tr key={i}>
                  <td className="py-2.5 pr-4">{jf.requirement}</td>
                  <td className="py-2.5 pr-4 font-mono text-xs whitespace-nowrap">
                    {jf.level != null ? `Level ${jf.level}` : "Not established"}
                  </td>
                  <td className="py-2.5">
                    <div className="flex flex-wrap gap-1">
                      {(jf.evidence || []).map((ev, j) => (
                        <EvidenceChip key={j} ev={ev} interviewId={interview.id} onOpen={onOpenEvidence} />
                      ))}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Searchable Heuristics */}
      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-semibold">Heuristics Audit ({heuristics.length})</h2>
          <input
            type="search"
            value={heuristicFilter}
            onChange={(e) => setHeuristicFilter(e.target.value)}
            placeholder="Filter heuristics..."
            aria-label="Filter heuristics"
            className="rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1 text-xs"
          />
        </div>
        <div tabIndex={0} aria-label="Heuristics audit table" className="overflow-x-auto max-h-80 overflow-y-auto focus:outline-none focus:ring-2 focus:ring-indigo-500 rounded">
          <table className="w-full text-xs text-left border-collapse">
            <thead>
              <tr className="border-b border-slate-200 dark:border-slate-800 text-slate-500 uppercase">
                <th className="py-2 pr-3">Name</th>
                <th className="py-2 pr-3">Value</th>
                <th className="py-2">Engine Note / Source</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200 dark:divide-slate-800 font-mono">
              {heuristics.map((h, i) => (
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
