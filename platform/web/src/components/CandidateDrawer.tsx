import React, { useEffect, useState } from "react";
import { X, Play, Bot, AlertTriangle, Edit3, RefreshCw } from "lucide-react";
import { api } from "../api/client";
import { EvidenceChipButton, type EvidenceTarget } from "./EvidenceViewer";

export function CandidateDrawer({
  candidateId,
  jobId,
  blindMode,
  onClose,
  onOpenEvidence,
  onStartInterview,
  onChanged,
}: {
  candidateId: string | null;
  jobId?: string | null;
  blindMode: boolean;
  onClose: () => void;
  onOpenEvidence: (target: EvidenceTarget) => void;
  onStartInterview: (candidateId: string, mode: "copilot" | "ai_only") => void;
  onChanged: () => void;
}) {
  const [cand, setCand] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [overrideField, setOverrideField] = useState("projects[0].title");
  const [overrideValue, setOverrideValue] = useState("");
  const [overrideReason, setOverrideReason] = useState("");
  const [showOverride, setShowOverride] = useState(false);

  const load = async () => {
    if (!candidateId) return;
    setErr(null);
    try {
      setCand(await api.getCandidate(candidateId));
    } catch (e: any) {
      setErr(e.message);
    }
  };

  useEffect(() => {
    if (!candidateId) {
      setCand(null);
      return;
    }
    load();
  }, [candidateId]);

  if (!candidateId) return null;

  const handleOverride = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.overrideCandidate(candidateId, {
        actor: "operator",
        field_path: overrideField,
        new_value: overrideValue,
        reason: overrideReason,
      });
      setShowOverride(false);
      setOverrideValue("");
      setOverrideReason("");
      await load();
      onChanged();
    } catch (e: any) {
      setErr(e.message);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/40" role="dialog" aria-modal="true" aria-label="Candidate details drawer">
      <div className="w-full max-w-3xl bg-white dark:bg-slate-900 h-full shadow-2xl border-l border-slate-200 dark:border-slate-800 flex flex-col">
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-slate-200 dark:border-slate-800">
          <div>
            <h2 className="text-base font-semibold">
              {cand ? cand.candidate_label : "Loading..."}
              {cand?.manual_override && (
                <span className="ml-2 rounded bg-amber-100 dark:bg-amber-950 text-amber-800 dark:text-amber-200 px-1.5 py-0.5 text-[10px] font-mono">
                  manual override
                </span>
              )}
            </h2>
            {cand && !blindMode && cand.identity?.name && (
              <p className="text-xs text-slate-500">{cand.identity.name}</p>
            )}
          </div>
          <button type="button" onClick={onClose} aria-label="Close candidate drawer" className="p-1.5 rounded hover:bg-slate-100 dark:hover:bg-slate-800">
            <X className="w-4 h-4" />
          </button>
        </div>

        <div tabIndex={0} aria-label="Candidate profile and brief" className="flex-1 overflow-y-auto p-5 space-y-5 text-sm">
          {err && <div role="alert" className="rounded bg-rose-50 dark:bg-rose-950/60 border border-rose-300 dark:border-rose-800 p-3 text-xs text-rose-800 dark:text-rose-200">{err}</div>}

          {cand && (
            <>
              {/* Action bar */}
              <div className="flex flex-wrap items-center gap-2">
                <span className="rounded bg-slate-100 dark:bg-slate-800 px-2 py-1 text-xs font-mono">state: {cand.state}</span>
                {cand.needs_ocr && <span className="rounded bg-amber-100 text-amber-900 px-2 py-1 text-xs font-mono">needs OCR</span>}
                {cand.state === "Failed" && (
                  <button
                    type="button"
                    onClick={async () => {
                      await api.retryCandidate(cand.candidate_id);
                      await load();
                      onChanged();
                    }}
                    className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1 text-xs"
                  >
                    <RefreshCw className="w-3.5 h-3.5" /> Retry
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => onStartInterview(cand.candidate_id, "copilot")}
                  className="inline-flex items-center gap-1 rounded bg-indigo-600 hover:bg-indigo-700 text-white px-3 py-1.5 text-xs font-medium"
                >
                  <Play className="w-3.5 h-3.5" /> Copilot interview
                </button>
                <button
                  type="button"
                  onClick={() => onStartInterview(cand.candidate_id, "ai_only")}
                  className="inline-flex items-center gap-1 rounded bg-purple-700 hover:bg-purple-800 text-white px-3 py-1.5 text-xs font-medium"
                >
                  <Bot className="w-3.5 h-3.5" /> AI-only interview
                </button>
                <button
                  type="button"
                  onClick={() => setShowOverride((s) => !s)}
                  className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1.5 text-xs"
                >
                  <Edit3 className="w-3.5 h-3.5" /> Override field
                </button>
              </div>

              {showOverride && (
                <form onSubmit={handleOverride} className="rounded border border-slate-200 dark:border-slate-800 p-3 space-y-2 text-xs bg-slate-50 dark:bg-slate-950">
                  <div className="grid sm:grid-cols-2 gap-2">
                    <input value={overrideField} onChange={(e) => setOverrideField(e.target.value)} placeholder="Field path" className="rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 font-mono" />
                    <input value={overrideValue} onChange={(e) => setOverrideValue(e.target.value)} placeholder="New value" required className="rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1" />
                  </div>
                  <input value={overrideReason} onChange={(e) => setOverrideReason(e.target.value)} placeholder="Reason for manual override" required className="w-full rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1" />
                  <button type="submit" className="rounded bg-slate-900 dark:bg-slate-100 text-white dark:text-slate-900 px-3 py-1 font-medium">Save override</button>
                </form>
              )}

              {/* Priority Entry */}
              {cand.priority && (
                <section className="rounded-md border border-indigo-200 dark:border-indigo-800 bg-indigo-50/40 dark:bg-indigo-950/30 p-3.5 space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="font-semibold text-xs uppercase text-indigo-800 dark:text-indigo-200">Pre-Interview Priority</h3>
                    <span className="font-mono text-xs font-semibold">
                      {cand.priority.midpoint?.toFixed(2)} [{cand.priority.score_lower?.toFixed(2)}, {cand.priority.score_upper?.toFixed(2)}]
                    </span>
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {(cand.priority.verification_chips || []).map((ch: any, ci: number) => {
                      const label = typeof ch === "string" ? ch : ch.label || ch.code;
                      const detail = typeof ch === "string" ? ch : ch.detail || ch.label;
                      return (
                        <span key={ch.code || ci} title={detail} className="inline-flex items-center gap-1 rounded bg-amber-100 dark:bg-amber-950 text-amber-900 dark:text-amber-200 px-2 py-0.5 text-[11px] font-mono">
                          <AlertTriangle className="w-3 h-3" /> {label}
                        </span>
                      );
                    })}
                  </div>
                  <ul className="list-disc pl-5 text-xs space-y-0.5">
                    {(cand.priority.reasons || []).map((r: string, i: number) => <li key={i}>{r}</li>)}
                  </ul>
                </section>
              )}

              {/* Extracted Profile */}
              {cand.profile && (
                <section className="space-y-2">
                  <h3 className="font-semibold text-xs uppercase text-slate-500">Extracted Resume Profile (Provenance)</h3>
                  {(cand.profile.projects || []).map((p: any, i: number) => (
                    <div key={i} className="rounded border border-slate-200 dark:border-slate-800 p-3 text-xs space-y-1">
                      <div className="font-semibold">{p.title?.value ?? p.title ?? p.name}</div>
                      {Array.isArray(p.technologies) && p.technologies.length > 0 && (
                        <div className="text-slate-500 font-mono">
                          Tech: {p.technologies.map((t: any) => t.value ?? t).join(", ")}
                        </div>
                      )}
                      {p.title?.provenance && (
                        <div className="text-[11px] text-slate-500">
                          line {p.title.provenance.line} ({p.title.rule})
                        </div>
                      )}
                    </div>
                  ))}
                </section>
              )}

              {/* Repositories */}
              <section className="space-y-2">
                <h3 className="font-semibold text-xs uppercase text-slate-500">Repositories ({(cand.repos || []).length})</h3>
                {(cand.repos || []).length === 0 ? (
                  <p className="text-xs text-slate-500">No repositories linked/found.</p>
                ) : (
                  <div className="space-y-2">
                    {(cand.repos || []).map((r: any, i: number) => (
                      <div key={i} className="rounded border border-slate-200 dark:border-slate-800 p-2.5 text-xs flex flex-wrap justify-between gap-2">
                        <div>
                          <div className="font-semibold font-mono">{r.name}</div>
                          <div className="text-slate-500">{r.url || r.status} • {r.match_method || r.provenance || "resolved"}</div>
                        </div>
                        <span className="font-mono text-[11px]">{r.head_sha ? String(r.head_sha).slice(0, 10) : r.reason || "—"}</span>
                      </div>
                    ))}
                  </div>
                )}
              </section>

              {/* Brief & Evidence chips */}
              {cand.brief && (
                <section className="space-y-3">
                  <h3 className="font-semibold text-xs uppercase text-slate-500">Engine Brief &amp; Evidence Links</h3>
                  <p className="text-xs text-slate-700 dark:text-slate-300">{cand.brief.summary}</p>
                  {(cand.brief.projects || []).map((bp: any) => (
                    <div key={bp.repo || bp.name} className="rounded border border-slate-200 dark:border-slate-800 p-3 space-y-2 text-xs">
                      <div className="flex justify-between font-semibold">
                        <span>{bp.name}</span>
                        <span className="font-mono">build={bp.build_status}</span>
                      </div>
                      {(bp.claims || []).map((cl: any, ci: number) => (
                        <div key={ci} className="border-t border-slate-100 dark:border-slate-800 pt-1.5 space-y-1">
                          <div>
                            <span className="font-mono uppercase text-[10px] mr-1.5 px-1 py-0.5 rounded bg-slate-100 dark:bg-slate-800">{cl.status}</span>
                            {cl.claim}
                          </div>
                          <div className="flex flex-wrap gap-1">
                            {(cl.evidence || []).map((ev: any, ei: number) => (
                              <EvidenceChipButton
                                key={ei}
                                ev={ev}
                                candidateId={cand.candidate_id}
                                jobId={jobId || undefined}
                                onOpen={onOpenEvidence}
                              />
                            ))}
                          </div>
                        </div>
                      ))}
                      {(bp.statements || []).map((st: any, si: number) => (
                        <div key={si} className="border-t border-slate-100 dark:border-slate-800 pt-1.5 space-y-1 text-slate-600 dark:text-slate-400">
                          <div>{st.text}</div>
                          <div className="flex flex-wrap gap-1">
                            {(st.evidence || []).map((ev: any, ei: number) => (
                              <EvidenceChipButton
                                key={ei}
                                ev={ev}
                                candidateId={cand.candidate_id}
                                jobId={jobId || undefined}
                                onOpen={onOpenEvidence}
                              />
                            ))}
                          </div>
                        </div>
                      ))}
                    </div>
                  ))}
                  {jobId && (
                    <button
                      type="button"
                      onClick={() => onOpenEvidence({ type: "job_description", job_id: jobId })}
                      className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1 text-xs font-mono"
                    >
                      View Job Description source
                    </button>
                  )}
                </section>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
