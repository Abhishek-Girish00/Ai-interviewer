import React, { useEffect, useState } from "react";
import { X, AlertTriangle, Code2, GitCommit, Terminal, FileText, MessageSquare } from "lucide-react";
import { api } from "../api/client";

export interface EvidenceTarget {
  type: "code" | "commit" | "build" | "answer" | "resume" | "job_description";
  candidate_id?: string;
  interview_id?: string;
  job_id?: string;
  repo?: string;
  path?: string;
  start_line?: number;
  end_line?: number;
  commit?: string;
  turn?: number;
  line?: number;
  quote?: string;
}

export function EvidenceChipButton({
  ev,
  candidateId,
  jobId,
  interviewId,
  onOpen,
}: {
  ev: any;
  candidateId?: string;
  jobId?: string;
  interviewId?: string;
  onOpen: (target: EvidenceTarget) => void;
}) {
  const kind = ev.type || "code";
  let label = kind;
  if (kind === "code") label = `code: ${ev.path}:${ev.start_line}-${ev.end_line}`;
  else if (kind === "commit") label = `commit: ${String(ev.commit || "").slice(0, 7)}`;
  else if (kind === "build") label = `build: ${ev.repo}`;
  else if (kind === "answer") label = `answer: turn ${ev.turn}`;
  else if (kind === "resume") label = `resume quote`;
  else if (kind === "job_description") label = `JD quote`;

  return (
    <button
      type="button"
      onClick={() =>
        onOpen({
          type: kind,
          candidate_id: candidateId,
          job_id: jobId,
          interview_id: interviewId,
          repo: ev.repo,
          path: ev.path,
          start_line: ev.start_line,
          end_line: ev.end_line,
          commit: ev.commit,
          turn: ev.turn,
          line: ev.line,
          quote: ev.quote,
        })
      }
      className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 bg-slate-100 dark:bg-slate-800 px-2 py-0.5 text-[11px] font-mono text-slate-800 dark:text-slate-200 hover:bg-indigo-50 dark:hover:bg-indigo-950 hover:border-indigo-400 transition-colors"
    >
      {label}
    </button>
  );
}

export function EvidenceViewer({
  target,
  onClose,
}: {
  target: EvidenceTarget | null;
  onClose: () => void;
}) {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (!target) {
      setData(null);
      return;
    }
    let active = true;
    setLoading(true);
    setErr(null);
    let prom: Promise<any>;
    if (target.type === "code") {
      prom = api.evidenceCode({
        candidate_id: target.candidate_id || "",
        repo: target.repo || "",
        file: target.path || "",
        start_line: target.start_line,
        end_line: target.end_line,
        quote: target.quote,
      });
    } else if (target.type === "commit") {
      prom = api.evidenceCommit({
        candidate_id: target.candidate_id || "",
        repo: target.repo || "",
        commit_sha: target.commit || "",
      });
    } else if (target.type === "build") {
      prom = api.evidenceBuild({
        candidate_id: target.candidate_id || "",
        repo: target.repo || "",
        quote: target.quote,
      });
    } else if (target.type === "answer") {
      prom = api.evidenceAnswer({
        interview_id: target.interview_id || "",
        turn: target.turn || 1,
        quote: target.quote,
      });
    } else if (target.type === "resume") {
      prom = api.evidenceResume({
        candidate_id: target.candidate_id || "",
        line: target.line,
        quote: target.quote,
      });
    } else {
      prom = api.evidenceJd({
        job_id: target.job_id || "",
        quote: target.quote,
      });
    }
    prom
      .then((res) => {
        if (active) setData(res);
      })
      .catch((e) => {
        if (active) setErr(e.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [target]);

  useEffect(() => {
    if (!target) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [target, onClose]);

  if (!target) return null;

  const iconMap: Record<string, React.ReactNode> = {
    code: <Code2 className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />,
    commit: <GitCommit className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />,
    build: <Terminal className="w-4 h-4 text-amber-600 dark:text-amber-400" />,
    answer: <MessageSquare className="w-4 h-4 text-sky-600 dark:text-sky-400" />,
    resume: <FileText className="w-4 h-4 text-violet-600 dark:text-violet-400" />,
    job_description: <FileText className="w-4 h-4 text-rose-600 dark:text-rose-400" />,
  };

  return (
    <div
      className="fixed inset-0 z-[60] flex justify-end bg-slate-900/40"
      role="dialog"
      aria-modal="true"
      aria-label="Evidence viewer drawer"
    >
      <div className="w-full max-w-2xl bg-white dark:bg-slate-900 h-full shadow-2xl border-l border-slate-200 dark:border-slate-800 flex flex-col">
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-slate-200 dark:border-slate-800">
          <div className="flex items-center gap-2">
            {iconMap[target.type]}
            <h2 className="text-sm font-semibold capitalize">Evidence: {target.type.replace("_", " ")}</h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close evidence viewer"
            className="p-1.5 rounded hover:bg-slate-100 dark:hover:bg-slate-800"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div tabIndex={0} aria-label="Evidence content" className="flex-1 overflow-y-auto p-5 space-y-4">
          {loading && <p className="text-sm text-slate-500">Resolving server-side evidence...</p>}
          {err && (
            <div role="alert" className="rounded border border-rose-300 dark:border-rose-800 bg-rose-50 dark:bg-rose-950/60 p-3 text-xs text-rose-800 dark:text-rose-200">
              {err}
            </div>
          )}

          {data && (
            <>
              {(data.error_chip || data.found === false || data.quote_matched === false) && (
                <div
                  data-testid="evidence-error-chip"
                  className="flex items-center gap-2 rounded border border-amber-400 dark:border-amber-700 bg-amber-50 dark:bg-amber-950/60 px-3 py-2 text-xs text-amber-900 dark:text-amber-200"
                >
                  <AlertTriangle className="w-4 h-4 shrink-0" />
                  <span>{data.error_chip || "Quote could not be verified verbatim in source artifact."}</span>
                </div>
              )}

              <div className="text-xs font-mono text-slate-500 flex flex-wrap gap-3">
                {data.repo && <span>repo: {data.repo}</span>}
                {data.file && <span>file: {data.file}</span>}
                {data.branch && <span>branch: {data.branch}</span>}
                {data.head_sha && <span>head: {String(data.head_sha).slice(0, 10)}</span>}
                {data.commit_sha && <span>commit: {String(data.commit_sha).slice(0, 10)}</span>}
                {data.status && <span>status: {data.status}</span>}
              </div>

              <div className="rounded-md border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 overflow-x-auto">
                <table className="w-full text-xs font-mono border-collapse">
                  <tbody>
                    {(data.lines || []).map((ln: any, idx: number) => {
                      const lineNo = ln.line ?? ln.line_number ?? idx + 1;
                      const text = ln.text ?? ln.content ?? String(ln);
                      const hi = Boolean(ln.highlighted ?? ln.match);
                      return (
                        <tr key={idx} className={hi ? "bg-amber-200/70 dark:bg-amber-900/50" : ""}>
                          <td className="select-none pr-3 pl-2 py-0.5 text-right text-slate-400 w-10 align-top">
                            {lineNo}
                          </td>
                          <td className="whitespace-pre pr-3 py-0.5 text-slate-900 dark:text-slate-100">
                            {text || " "}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
