import React, { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { CheckCircle2, AlertCircle, HelpCircle, Send, FileCheck, Pause, Play, RefreshCw } from "lucide-react";
import { api } from "../api";
import { EvidenceChip } from "../components/EvidenceDrawer";
import type { EvidenceRef, Feedback, Interview, Suggestion } from "../types";

export function CopilotPage({
  onOpenEvidence,
}: {
  onOpenEvidence: (interviewId: string, ev: EvidenceRef) => void;
}) {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();

  const [interview, setInterview] = useState<Interview | null>(null);
  const [suggestion, setSuggestion] = useState<Suggestion | null>(null);
  const [questionDraft, setQuestionDraft] = useState("");
  const [questionMode, setQuestionMode] = useState<"suggested" | "edited" | "custom">("suggested");
  const [askedOrigin, setAskedOrigin] = useState("suggested");
  const [answerText, setAnswerText] = useState("");
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [elapsedSec, setElapsedSec] = useState(0);

  const load = async (autoSuggest = true) => {
    if (!id) return;
    const iv = await api.getInterview(id);
    setInterview(iv);
    if (iv.status === "finished") {
      navigate(`/interviews/${id}/report`);
      return;
    }
    const lastSug = iv.protocol_state?.last_suggestion;
    if (lastSug) {
      setSuggestion(lastSug);
      if (lastSug.question && !iv.protocol_state?.pending_asked) {
        setQuestionDraft(lastSug.question);
        setQuestionMode("suggested");
      }
    } else if (autoSuggest && iv.protocol_state?.started && !iv.protocol_state?.pending_asked && iv.question_count < 10) {
      const sRes = await api.suggest(id);
      setSuggestion(sRes.suggestion);
      if (sRes.suggestion?.question) {
        setQuestionDraft(sRes.suggestion.question);
        setQuestionMode("suggested");
      }
    }
  };

  useEffect(() => {
    load().catch((e) => setErr(e.message));
  }, [id]);

  useEffect(() => {
    if (!interview?.started_at || interview.status === "finished") return;
    const timer = setInterval(() => {
      setElapsedSec(Math.max(0, Math.round(Date.now() / 1000 - (interview.started_at || 0))));
    }, 1000);
    return () => clearInterval(timer);
  }, [interview?.started_at, interview?.status]);

  const handleMarkAsked = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    if (!id || !interview || interview.question_count >= 10) return;
    setBusy(true);
    setErr(null);
    setNotice(null);
    try {
      const res = await api.asked(id, questionDraft, questionMode);
      if (res.sanitized_notice) setNotice(res.sanitized_notice);
      setAskedOrigin(questionMode);
      await load(false);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleRecordAnswer = async () => {
    if (!id) return;
    setBusy(true);
    setErr(null);
    setNotice(null);
    try {
      const res = await api.record(id, answerText);
      if (res.sanitized_notice) setNotice(res.sanitized_notice);
      setFeedback(res.feedback);
      setAnswerText("");
      await load(true);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleUseFollowUp = () => {
    if (!feedback?.follow_up) return;
    setQuestionDraft(feedback.follow_up);
    setQuestionMode("edited");
  };

  const handleFinalize = async () => {
    if (!id) return;
    setBusy(true);
    setErr(null);
    try {
      await api.report(id);
      navigate(`/interviews/${id}/report`);
    } catch (e: any) {
      setErr(e.message);
      setBusy(false);
    }
  };

  const handlePauseResume = async () => {
    if (!id || !interview) return;
    setBusy(true);
    try {
      if (interview.status === "paused") {
        await api.resumeInterview(id);
      } else {
        await api.pauseInterview(id);
      }
      await load(false);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  if (!interview) {
    return <div className="p-6 text-sm text-slate-600">Loading copilot workspace...</div>;
  }

  const pendingAsked = interview.protocol_state?.pending_asked;
  const maxReached = interview.question_count >= 10;

  return (
    <div
      className="space-y-4"
      onKeyDown={(e) => {
        if ((e.ctrlKey || e.metaKey) && e.key === "Enter" && pendingAsked && !busy) {
          handleRecordAnswer();
        }
      }}
    >
      {/* Top status bar */}
      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 px-4 py-3 flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-base font-semibold">{interview.visible_name}</h1>
            <span className="rounded bg-indigo-100 dark:bg-indigo-950 text-indigo-800 dark:text-indigo-200 px-2 py-0.5 text-xs font-mono">
              copilot
            </span>
            <span className="rounded bg-slate-100 dark:bg-slate-800 px-2 py-0.5 text-xs font-mono">
              {interview.question_count} / 10 questions
            </span>
            <span className="text-xs font-mono text-slate-500">
              {Math.floor(elapsedSec / 60)}m {elapsedSec % 60}s
            </span>
          </div>
          <p className="text-xs text-slate-500 truncate max-w-xl">{interview.job_title}</p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handlePauseResume}
            disabled={busy}
            className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1.5 text-xs font-medium cursor-pointer"
          >
            {interview.status === "paused" ? <Play className="w-3.5 h-3.5" /> : <Pause className="w-3.5 h-3.5" />}
            <span>{interview.status === "paused" ? "Resume" : "Pause"}</span>
          </button>
          <button
            type="button"
            onClick={handleFinalize}
            disabled={busy}
            className="inline-flex items-center gap-1.5 rounded bg-emerald-600 hover:bg-emerald-700 text-white px-3 py-1.5 text-xs font-medium cursor-pointer"
          >
            <FileCheck className="w-3.5 h-3.5" />
            <span>End interview &amp; get report</span>
          </button>
        </div>
      </div>

      {notice && (
        <div className="rounded-md bg-amber-50 dark:bg-amber-950/60 border border-amber-300 dark:border-amber-800 px-3 py-2 text-xs text-amber-900 dark:text-amber-200">
          {notice}
        </div>
      )}
      {err && (
        <div className="rounded-md bg-rose-50 dark:bg-rose-950/60 border border-rose-300 dark:border-rose-800 px-3 py-2 text-xs text-rose-800 dark:text-rose-200">
          {err}
        </div>
      )}

      {/* 3-pane layout */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
        {/* Left: Brief */}
        <section aria-label="Interviewer Brief" tabIndex={0} className="lg:col-span-4 rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-4 max-h-[75vh] overflow-y-auto focus:outline-none focus:ring-2 focus:ring-indigo-500">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100">Interviewer Brief</h2>
          {interview.brief?.summary && <p className="text-xs text-slate-700 dark:text-slate-300 leading-relaxed">{interview.brief.summary}</p>}

          {interview.brief?.projects?.map((proj) => (
            <div key={proj.repo} className="rounded-md border border-slate-200 dark:border-slate-800 p-3 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-xs">{proj.name}</span>
                <span className="text-[11px] font-mono rounded bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5">
                  build={proj.build_status}
                </span>
              </div>
              <p className="text-xs text-slate-600 dark:text-slate-400">{proj.overview}</p>
              <div className="text-[11px] text-indigo-700 dark:text-indigo-300">{proj.relevance}</div>
              <div className="space-y-1.5 pt-1">
                {proj.claims.map((cl, i) => (
                  <div key={i} className="text-xs space-y-1 border-t border-slate-100 dark:border-slate-800 pt-1.5">
                    <div className="flex items-start gap-1.5">
                      <span
                        className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-mono uppercase ${
                          cl.status === "verified"
                            ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200"
                            : cl.status === "contradicted"
                            ? "bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-200"
                            : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                        }`}
                      >
                        {cl.status}
                      </span>
                      <span className="text-slate-800 dark:text-slate-200">{cl.claim}</span>
                    </div>
                    {cl.evidence && cl.evidence.length > 0 && (
                      <div className="flex flex-wrap gap-1">
                        {cl.evidence.map((ev, j) => (
                          <EvidenceChip key={j} ev={ev} interviewId={interview.id} onOpen={onOpenEvidence} />
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          ))}

          {interview.brief?.plan && (
            <div className="space-y-1">
              <h3 className="text-xs font-semibold uppercase text-slate-500">Plan</h3>
              <ol className="list-decimal pl-4 space-y-1 text-xs text-slate-700 dark:text-slate-300">
                {interview.brief.plan.map((st, idx) => (
                  <li key={idx}>
                    <span className="font-mono">[{st.area}]</span> {st.focus || st.goal || st.topic}
                  </li>
                ))}
              </ol>
            </div>
          )}
        </section>

        {/* Center: Active turn & feedback */}
        <section aria-label="Interview Turn Controls" className="lg:col-span-5 space-y-4">
          {maxReached ? (
            <div className="rounded-lg border border-amber-300 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/60 p-4 text-sm space-y-2">
              <div className="font-semibold">Maximum of 10 questions reached</div>
              <p className="text-xs">Question 11 is blocked by protocol rules. Click &ldquo;End interview &amp; get report&rdquo; to finalize.</p>
            </div>
          ) : !pendingAsked ? (
            <form onSubmit={handleMarkAsked} className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-3">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold">Suggested Question</h2>
                {suggestion?.area && (
                  <span className="text-xs font-mono rounded bg-slate-100 dark:bg-slate-800 px-2 py-0.5">
                    {suggestion.area} {suggestion.project ? `• ${suggestion.project}` : ""}
                  </span>
                )}
              </div>

              {suggestion?.reason && <p className="text-xs text-slate-600 dark:text-slate-400">{suggestion.reason}</p>}
              {suggestion?.answer_key_hint && (
                <details className="text-xs bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded p-2">
                  <summary className="cursor-pointer font-medium">What a strong answer covers (engine hint)</summary>
                  <p className="mt-1 text-slate-700 dark:text-slate-300">{suggestion.answer_key_hint}</p>
                </details>
              )}

              <div className="flex gap-2 text-xs">
                {(["suggested", "edited", "custom"] as const).map((m) => (
                  <button
                    key={m}
                    type="button"
                    onClick={() => {
                      setQuestionMode(m);
                      if (m === "suggested" && suggestion?.question) setQuestionDraft(suggestion.question);
                      if (m === "custom") setQuestionDraft("");
                    }}
                    className={`rounded border px-2 py-1 capitalize cursor-pointer ${
                      questionMode === m ? "border-indigo-600 bg-indigo-50 dark:bg-indigo-950 font-medium" : "border-slate-300 dark:border-slate-700"
                    }`}
                  >
                    {m === "suggested" ? "Ask suggested" : m === "edited" ? "Modify" : "Write own"}
                  </button>
                ))}
              </div>

              <textarea
                rows={4}
                value={questionDraft}
                onChange={(e) => {
                  setQuestionDraft(e.target.value);
                  if (suggestion?.question && e.target.value !== suggestion.question && questionMode === "suggested") {
                    setQuestionMode("edited");
                  }
                }}
                aria-label="Question to ask candidate"
                className="w-full rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2 text-sm"
              />

              {suggestion?.evidence && suggestion.evidence.length > 0 && (
                <div className="flex flex-wrap gap-1">
                  {suggestion.evidence.map((ev, j) => (
                    <EvidenceChip key={j} ev={ev} interviewId={interview.id} onOpen={onOpenEvidence} />
                  ))}
                </div>
              )}

              <button
                type="submit"
                disabled={busy || !questionDraft.trim()}
                className="w-full inline-flex items-center justify-center gap-1.5 rounded-md bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white px-4 py-2 text-sm font-medium cursor-pointer"
              >
                <Send className="w-4 h-4" />
                <span>Mark question as asked ({questionMode})</span>
              </button>
            </form>
          ) : (
            <div className="rounded-lg border border-indigo-300 dark:border-indigo-800 bg-white dark:bg-slate-900 p-4 space-y-3">
              <div className="flex items-center justify-between text-xs">
                <span className="font-semibold text-indigo-700 dark:text-indigo-300">Currently Asked Question</span>
                <span className="font-mono rounded bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5">{pendingAsked.origin}</span>
              </div>
              <p className="text-sm font-medium text-slate-900 dark:text-slate-100">{pendingAsked.question_text}</p>
              <div>
                <label htmlFor="candidate-answer-box" className="block text-xs font-medium text-slate-600 dark:text-slate-400 mb-1">
                  Record Candidate Answer (Ctrl/Cmd + Enter to submit)
                </label>
                <textarea
                  id="candidate-answer-box"
                  rows={5}
                  value={answerText}
                  onChange={(e) => setAnswerText(e.target.value)}
                  placeholder="Paste or type what the candidate answered..."
                  className="w-full rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2 text-sm"
                />
              </div>
              <button
                type="button"
                disabled={busy}
                onClick={handleRecordAnswer}
                className="w-full rounded-md bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white px-4 py-2 text-sm font-medium cursor-pointer"
              >
                Record answer &amp; evaluate
              </button>
            </div>
          )}

          {feedback && (
            <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-2">
              <h3 className="text-xs font-semibold uppercase text-slate-500">Latest Turn Feedback</h3>
              <p className="text-sm text-slate-800 dark:text-slate-200">{feedback.assessment}</p>
              {feedback.evidence && feedback.evidence.length > 0 && (
                <div className="flex flex-wrap gap-1">
                  {feedback.evidence.map((ev, j) => (
                    <EvidenceChip key={j} ev={ev} interviewId={interview.id} onOpen={onOpenEvidence} />
                  ))}
                </div>
              )}
              {feedback.follow_up && (
                <div className="rounded bg-indigo-50 dark:bg-indigo-950/60 border border-indigo-200 dark:border-indigo-800 p-2.5 text-xs space-y-1.5">
                  <div className="font-medium text-indigo-900 dark:text-indigo-200">Suggested follow-up: {feedback.follow_up}</div>
                  {!pendingAsked && !maxReached && (
                    <button
                      type="button"
                      onClick={handleUseFollowUp}
                      className="inline-flex items-center gap-1 rounded bg-indigo-600 text-white px-2 py-1 text-xs cursor-pointer"
                    >
                      <RefreshCw className="w-3 h-3" />
                      <span>Use this follow-up</span>
                    </button>
                  )}
                </div>
              )}
            </div>
          )}
        </section>

        {/* Right: Live 3-column Notes */}
        <section aria-label="Live Verification Notes" tabIndex={0} className="lg:col-span-3 rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-4 max-h-[75vh] overflow-y-auto focus:outline-none focus:ring-2 focus:ring-indigo-500">
          <h2 className="text-sm font-semibold">Live Notes</h2>

          <div>
            <h3 className="flex items-center gap-1.5 text-xs font-semibold text-emerald-700 dark:text-emerald-300 mb-1.5">
              <CheckCircle2 className="w-3.5 h-3.5" />
              <span>Verified ({interview.notes?.verified?.length ?? 0})</span>
            </h3>
            <div className="space-y-2">
              {(interview.notes?.verified || []).map((n, i) => (
                <div key={i} className="rounded bg-emerald-50/70 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-900 p-2 text-xs space-y-1">
                  <div>{n.text}</div>
                  {n.evidence?.map((ev, j) => (
                    <EvidenceChip key={j} ev={ev} interviewId={interview.id} onOpen={onOpenEvidence} />
                  ))}
                </div>
              ))}
            </div>
          </div>

          <div>
            <h3 className="flex items-center gap-1.5 text-xs font-semibold text-rose-700 dark:text-rose-300 mb-1.5">
              <AlertCircle className="w-3.5 h-3.5" />
              <span>Contradicted ({interview.notes?.contradicted?.length ?? 0})</span>
            </h3>
            <div className="space-y-2">
              {(interview.notes?.contradicted || []).map((n, i) => (
                <div key={i} className="rounded bg-rose-50/70 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-900 p-2 text-xs space-y-1">
                  <div>{n.text}</div>
                  {n.evidence?.map((ev, j) => (
                    <EvidenceChip key={j} ev={ev} interviewId={interview.id} onOpen={onOpenEvidence} />
                  ))}
                </div>
              ))}
            </div>
          </div>

          <div>
            <h3 className="flex items-center gap-1.5 text-xs font-semibold text-amber-700 dark:text-amber-300 mb-1.5">
              <HelpCircle className="w-3.5 h-3.5" />
              <span>Unclear ({interview.notes?.unclear?.length ?? 0})</span>
            </h3>
            <div className="space-y-2">
              {(interview.notes?.unclear || []).map((n, i) => (
                <div key={i} className="rounded bg-amber-50/70 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-900 p-2 text-xs space-y-1">
                  <div>{n.text}</div>
                  {n.evidence?.map((ev, j) => (
                    <EvidenceChip key={j} ev={ev} interviewId={interview.id} onOpen={onOpenEvidence} />
                  ))}
                </div>
              ))}
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
