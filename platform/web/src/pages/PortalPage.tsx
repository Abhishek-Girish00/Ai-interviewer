import React, { useEffect, useState } from "react";
import { Send, CheckCircle2 } from "lucide-react";
import { api } from "../api/client";

export function PortalPage({ token }: { token: string }) {
  const [state, setState] = useState<any>(null);
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api.portalState(token).then(setState).catch((e) => setErr(e.message));
  }, [token]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      const res = await api.portalAnswer(token, answer);
      setAnswer("");
      setState(res);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="min-h-screen bg-slate-50 dark:bg-slate-950 px-4 py-12">
      <div className="max-w-2xl mx-auto space-y-6">
        <div className="border-b border-slate-200 dark:border-slate-800 pb-4 flex items-center justify-between">
          <div>
            <h1 className="text-xl font-semibold">Technical Interview</h1>
            {state && <p className="text-xs font-mono text-slate-500">{state.candidate_label}</p>}
          </div>
          {state && (
            <span className="rounded bg-slate-100 dark:bg-slate-800 px-2.5 py-1 text-xs font-mono">
              Question {Math.min(state.max_questions, (state.question_number || 0) + (state.completed ? 0 : 1))} of {state.max_questions}
            </span>
          )}
        </div>

        {err && <div role="alert" className="rounded border border-rose-300 bg-rose-50 p-4 text-sm text-rose-800">{err}</div>}

        {state?.expired ? (
          <div className="rounded-lg border border-amber-300 bg-amber-50 p-6 text-sm text-amber-900">
            This interview link has expired.
          </div>
        ) : state?.completed ? (
          <div className="rounded-lg border border-emerald-300 bg-emerald-50 p-6 text-center space-y-2">
            <CheckCircle2 className="w-8 h-8 text-emerald-600 mx-auto" />
            <h2 className="text-lg font-medium text-emerald-900">Interview Completed</h2>
            <p className="text-sm text-emerald-800">Thank you for completing your responses.</p>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-6 space-y-4">
            <p className="text-base font-medium leading-relaxed">
              {state?.current_question || "Ready to begin your technical interview. Click submit when ready or wait for question generation."}
            </p>
            <textarea
              aria-label="Your answer"
              rows={6}
              value={answer}
              onChange={(e) => setAnswer(e.target.value)}
              placeholder="Write your technical response here..."
              className="w-full rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 p-3 text-sm"
            />
            <button type="submit" disabled={busy || !answer.trim()} className="inline-flex items-center gap-1.5 rounded bg-indigo-600 disabled:opacity-50 text-white px-4 py-2 text-sm font-medium">
              <Send className="w-4 h-4" /> Submit answer
            </button>
          </form>
        )}
      </div>
    </main>
  );
}
