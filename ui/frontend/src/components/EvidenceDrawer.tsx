import React, { useEffect, useState } from "react";
import hljs from "highlight.js";
import { X, AlertTriangle, Code2, GitCommit, Terminal, FileText, MessageSquare } from "lucide-react";
import { api } from "../api";
import type { EvidenceRef } from "../types";

export function EvidenceChip({
  ev,
  interviewId,
  onOpen,
}: {
  ev: EvidenceRef;
  interviewId: string;
  onOpen: (interviewId: string, ev: EvidenceRef) => void;
}) {
  let label: string = ev.type;
  if (ev.type === "code") label = `code: ${ev.path}:${ev.start_line}-${ev.end_line}`;
  else if (ev.type === "commit") label = `commit: ${ev.commit.slice(0, 7)}`;
  else if (ev.type === "build") label = `build: ${ev.repo}`;
  else if (ev.type === "answer") label = `answer: turn ${ev.turn}`;
  else if (ev.type === "resume") label = `resume quote`;
  else if (ev.type === "job_description") label = `JD quote`;

  return (
    <button
      type="button"
      onClick={() => onOpen(interviewId, ev)}
      className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 bg-slate-100 dark:bg-slate-800 px-2 py-0.5 text-xs font-mono text-slate-800 dark:text-slate-200 hover:bg-indigo-50 dark:hover:bg-indigo-950 hover:border-indigo-400 transition-colors cursor-pointer"
    >
      {label}
    </button>
  );
}

function renderHighlightedSpan(content: string, start?: number | null, end?: number | null) {
  if (start == null || end == null || start < 0 || end <= start || end > content.length) {
    return <pre className="whitespace-pre-wrap text-xs font-mono leading-relaxed text-slate-800 dark:text-slate-200">{content}</pre>;
  }
  const before = content.slice(0, start);
  const match = content.slice(start, end);
  const after = content.slice(end);
  return (
    <pre className="whitespace-pre-wrap text-xs font-mono leading-relaxed text-slate-800 dark:text-slate-200">
      {before}
      <mark className="bg-amber-200 dark:bg-amber-700/80 text-slate-950 dark:text-white px-0.5 rounded">{match}</mark>
      {after}
    </pre>
  );
}

export function EvidenceDrawer({
  target,
  onClose,
}: {
  target: { interviewId: string; ev: EvidenceRef } | null;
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
    api
      .resolveEvidence(target.interviewId, target.ev)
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
      className="fixed inset-0 z-50 flex justify-end bg-slate-900/40 backdrop-blur-[1px]"
      role="dialog"
      aria-modal="true"
      aria-label="Evidence details drawer"
    >
      <div className="w-full max-w-2xl bg-white dark:bg-slate-900 h-full shadow-2xl border-l border-slate-200 dark:border-slate-800 flex flex-col">
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-slate-200 dark:border-slate-800">
          <div className="flex items-center gap-2">
            {iconMap[target.ev.type]}
            <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100 capitalize">
              Evidence: {target.ev.type.replace("_", " ")}
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close evidence drawer"
            className="p-1.5 rounded-md text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          {loading && <p className="text-sm text-slate-600 dark:text-slate-400">Resolving server-side evidence...</p>}
          {err && (
            <div className="rounded-md bg-rose-50 dark:bg-rose-950/60 border border-rose-300 dark:border-rose-800 p-3 text-sm text-rose-800 dark:text-rose-200">
              {err}
            </div>
          )}

          {data && (
            <>
              {data.error_chip && (
                <div className="flex items-center gap-2 rounded-md bg-amber-50 dark:bg-amber-950/60 border border-amber-300 dark:border-amber-800 px-3 py-2 text-xs text-amber-900 dark:text-amber-200">
                  <AlertTriangle className="w-4 h-4 shrink-0" />
                  <span>{data.error_chip}</span>
                </div>
              )}

              {data.kind === "code" && data.lines && (
                <div className="rounded-md border border-slate-200 dark:border-slate-700 overflow-hidden">
                  <div className="bg-slate-100 dark:bg-slate-800 px-3 py-1.5 text-xs font-mono flex justify-between text-slate-700 dark:text-slate-300">
                    <span>
                      {data.repo} / {data.file}
                    </span>
                    <span>
                      lines {data.highlight_start}-{data.highlight_end} ({data.total_lines} total)
                    </span>
                  </div>
                  <div className="overflow-x-auto bg-white dark:bg-slate-950 p-2">
                    <table className="w-full text-xs font-mono border-collapse">
                      <tbody>
                        {data.lines.map((ln: any) => {
                          let highlightedHtml = "";
                          try {
                            highlightedHtml = hljs.highlightAuto(ln.text || " ").value;
                          } catch {
                            highlightedHtml = ln.text;
                          }
                          return (
                            <tr
                              key={ln.line}
                              className={
                                ln.highlighted
                                  ? "bg-amber-100/80 dark:bg-amber-900/40"
                                  : ""
                              }
                            >
                              <td className="select-none pr-3 pl-1 text-right text-slate-400 w-10 align-top">
                                {ln.line}
                              </td>
                              <td
                                className="whitespace-pre text-slate-900 dark:text-slate-100"
                                dangerouslySetInnerHTML={{ __html: highlightedHtml || "&nbsp;" }}
                              />
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {data.kind === "commit" && (
                <div className="space-y-2">
                  <div className="text-xs font-mono text-slate-600 dark:text-slate-400">
                    {data.repo} @ {data.sha}
                  </div>
                  <pre className="rounded-md border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 p-3 text-xs font-mono whitespace-pre-wrap overflow-x-auto">
                    {data.content}
                  </pre>
                </div>
              )}

              {(data.kind === "build" || data.kind === "answer" || data.kind === "resume" || data.kind === "job_description") && (
                <div className="space-y-2">
                  {data.kind === "build" && (
                    <div className="text-xs font-mono text-slate-600 dark:text-slate-400">
                      {data.repo} — <code>{data.command}</code> (status: {data.status}, exit {data.exit_code})
                    </div>
                  )}
                  {data.kind === "answer" && (
                    <div className="text-xs font-mono text-slate-600 dark:text-slate-400">
                      Transcript Turn {data.turn}
                    </div>
                  )}
                  <div className="rounded-md border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 p-3 overflow-x-auto">
                    {renderHighlightedSpan(data.content || "", data.highlight_start, data.highlight_end)}
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
