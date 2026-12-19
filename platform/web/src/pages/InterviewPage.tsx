import React, { useEffect, useRef, useState } from "react";
import { Play, Pause, Send, FileCheck, RefreshCw, History, CheckCircle2, AlertCircle, HelpCircle, ExternalLink, Bot } from "lucide-react";
import { api } from "../api/client";
import { EvidenceChipButton, type EvidenceTarget } from "../components/EvidenceViewer";

export function InterviewPage({
  interviewId,
  onOpenEvidence,
  onOpenReport,
  onBack,
}: {
  interviewId: string;
  onOpenEvidence: (target: EvidenceTarget) => void;
  onOpenReport: (interviewId: string) => void;
  onBack: () => void;
}) {
  const [interview, setInterview] = useState<any>(null);
  const [brief, setBrief] = useState<any>(null);
  const [personas, setPersonas] = useState<string[]>([]);
  const [selectedPersona, setSelectedPersona] = useState("A_genuine_fluent");
  const [questionDraft, setQuestionDraft] = useState("");
  const [questionMode, setQuestionMode] = useState<"suggested" | "edit" | "own">("suggested");
  const [answerDraft, setAnswerDraft] = useState("");
  const [replayRes, setReplayRes] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const didAutoSuggestRef = useRef<string | null>(null);

  const load = async (autoSuggest = false) => {
    const det = await api.getInterview(interviewId);
    const iv = det.interview || det;
    setInterview(iv);
    if (det.brief) setBrief(det.brief);
    else if (iv.candidate_id && !brief) {
      api.getCandidate(iv.candidate_id).then((c) => c.brief && setBrief(c.brief)).catch(() => {});
    }
    if (iv.current_suggestion?.question && iv.status === "awaiting_asked") {
      setQuestionDraft(iv.current_suggestion.question);
      setQuestionMode("suggested");
    }
    if (autoSuggest && iv.status === "awaiting_suggest" && iv.question_count < iv.max_questions && didAutoSuggestRef.current !== interviewId) {
      didAutoSuggestRef.current = interviewId;
      const sRes = await api.suggest(interviewId);
      setInterview(sRes.interview);
      if (sRes.suggestion?.question) {
        setQuestionDraft(sRes.suggestion.question);
        setQuestionMode("suggested");
      }
    }
  };

  useEffect(() => {
    api.getPersonas().then((r) => {
      const list = r.personas || [];
      setPersonas(list);
      if (list.length > 0) setSelectedPersona(list[0]);
    }).catch(() => {});
    load(true).catch((e) => setErr(e.message));
  }, [interviewId]);

  const handleSuggest = async () => {
    setBusy(true);
    setErr(null);
    try {
      const sRes = await api.suggest(interviewId);
      setInterview(sRes.interview);
      if (sRes.suggestion?.question) {
        setQuestionDraft(sRes.suggestion.question);
        setQuestionMode("suggested");
      }
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleAsk = async () => {
    setBusy(true);
    setErr(null);
    try {
      const q = questionMode === "suggested" ? (interview.current_suggestion?.question || questionDraft) : questionDraft;
      const res = await api.asked(interviewId, q);
      setInterview(res.interview);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleRecord = async () => {
    setBusy(true);
    setErr(null);
    try {
      const res = await api.record(interviewId, answerDraft);
      setInterview(res.interview);
      setAnswerDraft("");
      // Fetch notes explicitly and keep counter updated
      const nRes = await api.notes(interviewId);
      setInterview(nRes.interview);
      if (nRes.interview.question_count < nRes.interview.max_questions && nRes.interview.status === "awaiting_suggest") {
        const sRes = await api.suggest(interviewId);
        setInterview(sRes.interview);
        if (sRes.suggestion?.question) {
          setQuestionDraft(sRes.suggestion.question);
          setQuestionMode("suggested");
        }
      }
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleSimulateOne = async () => {
    setBusy(true);
    setErr(null);
    try {
      const res = await api.simulateStep(interviewId, { persona_id: selectedPersona });
      setInterview(res.interview);
      if (res.done || res.interview.question_count >= res.interview.max_questions) {
        return;
      }
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleSimulateAll = async () => {
    setBusy(true);
    setErr(null);
    try {
      let cur = interview;
      for (let i = 0; i < 12; i++) {
        if (!cur || cur.question_count >= cur.max_questions || ["ended", "reported", "completed"].includes(cur.status)) break;
        const res = await api.simulateStep(interviewId, { persona_id: selectedPersona });
        cur = res.interview;
        setInterview(cur);
        if (res.done || !cur.current_suggestion?.question && cur.status === "awaiting_end") break;
      }
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleEndAndReport = async () => {
    setBusy(true);
    setErr(null);
    try {
      if (!["ended", "reported", "completed"].includes(interview.status)) {
        const eRes = await api.endInterview(interviewId);
        setInterview(eRes.interview);
      }
      await api.report(interviewId);
      onOpenReport(interviewId);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handlePauseResume = async () => {
    setBusy(true);
    setErr(null);
    try {
      if (interview.status === "paused") {
        const res = await api.resumeInterview(interviewId);
        setInterview(res.interview);
      } else {
        const res = await api.pauseInterview(interviewId);
        setInterview(res.interview);
      }
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleReplay = async () => {
    setBusy(true);
    setErr(null);
    try {
      setReplayRes(await api.replayInterview(interviewId));
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  if (!interview) return <div className="p-6 text-sm text-slate-500">Loading interview...</div>;

  const isAiOnly = interview.mode === "ai_only";
  const maxReached = interview.question_count >= interview.max_questions;
  const notes = interview.latest_notes || { verified: [], contradicted: [], unclear: [] };
  const sug = interview.current_suggestion;
  const portalUrl = interview.portal_token ? `${window.location.origin}/portal/${interview.portal_token}` : null;

  return (
    <div className="space-y-4">
      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" onClick={onBack} className="text-xs text-indigo-600 dark:text-indigo-400 hover:underline">&larr; Back</button>
            <h1 className="text-base font-semibold">Interview ({interview.mode})</h1>
            <span className="rounded bg-slate-100 dark:bg-slate-800 px-2 py-0.5 text-xs font-mono" data-testid="question-counter">
              {interview.question_count} / {interview.max_questions}
            </span>
            <span className="rounded bg-indigo-50 dark:bg-indigo-950 text-indigo-800 dark:text-indigo-200 px-2 py-0.5 text-xs font-mono">
              {interview.status}
            </span>
            {interview.simulated_flag && (
              <span className="rounded bg-purple-100 dark:bg-purple-950 text-purple-800 dark:text-purple-200 px-2 py-0.5 text-xs font-mono">
                SIMULATED
              </span>
            )}
          </div>
          <p className="text-xs font-mono text-slate-500">{interview.interview_id}</p>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <button type="button" disabled={busy} onClick={handlePauseResume} className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1.5">
            {interview.status === "paused" ? <Play className="w-3.5 h-3.5" /> : <Pause className="w-3.5 h-3.5" />}
            <span>{interview.status === "paused" ? "Resume" : "Pause"}</span>
          </button>
          <button type="button" disabled={busy} onClick={handleReplay} className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1.5">
            <History className="w-3.5 h-3.5" />
            <span>Replay</span>
          </button>
          <button type="button" disabled={busy} onClick={handleEndAndReport} className="inline-flex items-center gap-1 rounded bg-emerald-600 hover:bg-emerald-700 text-white px-3 py-1.5 font-medium">
            <FileCheck className="w-3.5 h-3.5" />
            <span>End interview &amp; get report</span>
          </button>
        </div>
      </div>

      {err && <div role="alert" className="rounded border border-rose-300 dark:border-rose-800 bg-rose-50 dark:bg-rose-950/60 p-3 text-xs text-rose-800 dark:text-rose-200">{err}</div>}
      {replayRes && (
        <div className={`rounded border p-3 text-xs font-mono ${replayRes.identical ? "border-emerald-300 bg-emerald-50 dark:bg-emerald-950/50 text-emerald-900 dark:text-emerald-200" : "border-rose-300 bg-rose-50 text-rose-900"}`}>
          Replay status: {replayRes.identical ? "identical" : "diverged"} ({replayRes.event_count} events, checksum {String(replayRes.checksum || "").slice(0, 12)})
        </div>
      )}

      {isAiOnly && (
        <div className="rounded-lg border border-purple-200 dark:border-purple-800 bg-white dark:bg-slate-900 p-4 space-y-3 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="font-semibold flex items-center gap-1.5">
              <Bot className="w-4 h-4 text-purple-600" />
              <span>AI-Only Answer Sources (Questions Immutable)</span>
            </div>
            {portalUrl && (
              <a href={portalUrl} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-indigo-600 dark:text-indigo-400 hover:underline font-mono">
                <ExternalLink className="w-3.5 h-3.5" /> Open candidate portal link
              </a>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="persona-select" className="font-medium">Simulated persona:</label>
            <select
              id="persona-select"
              value={selectedPersona}
              onChange={(e) => setSelectedPersona(e.target.value)}
              className="rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2 py-1"
            >
              {personas.map((p) => <option key={p} value={p}>{p}</option>)}
            </select>
            <button type="button" disabled={busy || maxReached} onClick={handleSimulateOne} className="rounded border border-purple-400 px-3 py-1 font-medium text-purple-800 dark:text-purple-200">
              Simulate 1 step
            </button>
            <button type="button" disabled={busy || maxReached} onClick={handleSimulateAll} className="rounded bg-purple-700 hover:bg-purple-800 text-white px-3 py-1 font-medium">
              Run simulated AI-only interview
            </button>
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
        {/* Brief */}
        <section tabIndex={0} aria-label="Interviewer Brief" className="lg:col-span-4 rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-3 max-h-[70vh] overflow-y-auto text-xs">
          <h2 className="text-sm font-semibold">Brief</h2>
          {brief?.summary && <p className="text-slate-700 dark:text-slate-300">{brief.summary}</p>}
          {(brief?.projects || []).map((bp: any) => (
            <div key={bp.repo || bp.name} className="rounded border border-slate-200 dark:border-slate-800 p-2.5 space-y-1.5">
              <div className="font-semibold flex justify-between">
                <span>{bp.name}</span>
                <span className="font-mono">build={bp.build_status}</span>
              </div>
              {(bp.claims || []).map((cl: any, ci: number) => (
                <div key={ci} className="border-t border-slate-100 dark:border-slate-800 pt-1 space-y-1">
                  <div>
                    <span className="font-mono uppercase text-[10px] mr-1 px-1 py-0.5 rounded bg-slate-100 dark:bg-slate-800">{cl.status}</span>
                    {cl.claim}
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {(cl.evidence || []).map((ev: any, ei: number) => (
                      <EvidenceChipButton key={ei} ev={ev} candidateId={interview.candidate_id} jobId={interview.job_id} interviewId={interview.interview_id} onOpen={onOpenEvidence} />
                    ))}
                  </div>
                </div>
              ))}
            </div>
          ))}
        </section>

        {/* Active Turn */}
        <section aria-label="Active Interview Controls" className="lg:col-span-5 space-y-4">
          {maxReached ? (
            <div className="rounded-lg border border-amber-300 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/60 p-4 text-sm space-y-1">
              <div className="font-semibold">10 / 10 questions reached</div>
              <p className="text-xs">The eleventh question is blocked by protocol. End the interview to generate the final report.</p>
            </div>
          ) : interview.status === "awaiting_suggest" ? (
            <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-3 text-sm">
              <p className="text-xs text-slate-600 dark:text-slate-400">Request the next suggested question from the engine.</p>
              <button type="button" disabled={busy} onClick={handleSuggest} className="rounded bg-indigo-600 text-white px-4 py-2 text-xs font-medium">
                Get suggested question
              </button>
            </div>
          ) : interview.status === "awaiting_asked" ? (
            <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-3">
              <h2 className="text-sm font-semibold">Suggested Question</h2>
              {sug?.reason && <p className="text-xs text-slate-500">{sug.reason}</p>}
              {sug?.answer_key_hint && (
                <details className="text-xs rounded border border-slate-200 dark:border-slate-800 p-2 bg-slate-50 dark:bg-slate-950">
                  <summary className="cursor-pointer font-medium">Answer hint</summary>
                  <p className="mt-1">{sug.answer_key_hint}</p>
                </details>
              )}
              {!isAiOnly && (
                <div className="flex flex-wrap gap-2 text-xs">
                  <button type="button" onClick={() => { setQuestionMode("suggested"); setQuestionDraft(sug?.question || ""); }} className={`rounded border px-2 py-1 ${questionMode === "suggested" ? "border-indigo-600 bg-indigo-50 dark:bg-indigo-950" : "border-slate-300 dark:border-slate-700"}`}>Ask as suggested</button>
                  <button type="button" onClick={() => setQuestionMode("edit")} className={`rounded border px-2 py-1 ${questionMode === "edit" ? "border-indigo-600 bg-indigo-50 dark:bg-indigo-950" : "border-slate-300 dark:border-slate-700"}`}>Edit then ask</button>
                  <button type="button" onClick={() => { setQuestionMode("own"); setQuestionDraft(""); }} className={`rounded border px-2 py-1 ${questionMode === "own" ? "border-indigo-600 bg-indigo-50 dark:bg-indigo-950" : "border-slate-300 dark:border-slate-700"}`}>Ask my own</button>
                </div>
              )}
              <textarea
                aria-label="Question text"
                rows={4}
                readOnly={isAiOnly || questionMode === "suggested"}
                value={questionDraft}
                onChange={(e) => setQuestionDraft(e.target.value)}
                className="w-full rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 p-2.5 text-sm"
              />
              <button type="button" disabled={busy || !questionDraft.trim()} onClick={handleAsk} className="w-full inline-flex items-center justify-center gap-1.5 rounded bg-indigo-600 hover:bg-indigo-700 text-white px-4 py-2 text-sm font-medium">
                <Send className="w-4 h-4" /> Mark as asked
              </button>
            </div>
          ) : interview.status === "awaiting_record" ? (
            <div className="rounded-lg border border-indigo-300 dark:border-indigo-800 bg-white dark:bg-slate-900 p-4 space-y-3">
              <div className="text-xs font-semibold text-indigo-700 dark:text-indigo-300">Active question</div>
              <p className="text-sm font-medium">{questionDraft || sug?.question}</p>
              <textarea
                aria-label="Candidate answer"
                rows={5}
                value={answerDraft}
                onChange={(e) => setAnswerDraft(e.target.value)}
                placeholder="Type or paste candidate answer..."
                className="w-full rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 p-2.5 text-sm"
              />
              <button type="button" disabled={busy} onClick={handleRecord} className="w-full rounded bg-indigo-600 hover:bg-indigo-700 text-white px-4 py-2 text-sm font-medium">
                Submit answer
              </button>
            </div>
          ) : null}

          {interview.last_feedback && (
            <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-2 text-xs">
              <div className="font-semibold uppercase text-slate-500">Feedback</div>
              <p className="text-sm">{interview.last_feedback.assessment}</p>
              {interview.last_feedback.follow_up && !isAiOnly && !maxReached && (
                <button
                  type="button"
                  onClick={() => { setQuestionMode("edit"); setQuestionDraft(interview.last_feedback.follow_up); }}
                  className="inline-flex items-center gap-1 rounded bg-indigo-50 dark:bg-indigo-950 border border-indigo-300 dark:border-indigo-700 px-2.5 py-1 text-indigo-800 dark:text-indigo-200"
                >
                  <RefreshCw className="w-3 h-3" /> Use follow-up: {interview.last_feedback.follow_up}
                </button>
              )}
            </div>
          )}
        </section>

        {/* Live 3-column Notes */}
        <section tabIndex={0} aria-label="Live Notes" className="lg:col-span-3 rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-3 max-h-[70vh] overflow-y-auto text-xs">
          <h2 className="text-sm font-semibold">Live Notes</h2>
          <div>
            <h3 className="flex items-center gap-1 font-semibold text-emerald-700 dark:text-emerald-300 mb-1"><CheckCircle2 className="w-3.5 h-3.5" /> Verified ({(notes.verified || []).length})</h3>
            {(notes.verified || []).map((n: any, i: number) => <div key={i} className="rounded bg-emerald-50/70 dark:bg-emerald-950/40 p-2 mb-1">{n.text}</div>)}
          </div>
          <div>
            <h3 className="flex items-center gap-1 font-semibold text-rose-700 dark:text-rose-300 mb-1"><AlertCircle className="w-3.5 h-3.5" /> Contradicted ({(notes.contradicted || []).length})</h3>
            {(notes.contradicted || []).map((n: any, i: number) => <div key={i} className="rounded bg-rose-50/70 dark:bg-rose-950/40 p-2 mb-1">{n.text}</div>)}
          </div>
          <div>
            <h3 className="flex items-center gap-1 font-semibold text-amber-700 dark:text-amber-300 mb-1"><HelpCircle className="w-3.5 h-3.5" /> Unclear ({(notes.unclear || []).length})</h3>
            {(notes.unclear || []).map((n: any, i: number) => <div key={i} className="rounded bg-amber-50/70 dark:bg-amber-950/40 p-2 mb-1">{n.text}</div>)}
          </div>
        </section>
      </div>
    </div>
  );
}
