import React, { useEffect, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { Send, CheckCircle2 } from "lucide-react";
import { api } from "../api";

export function PortalPage() {
  const { id } = useParams<{ id: string }>();
  const [searchParams] = useSearchParams();
  const token = searchParams.get("token") || "";

  const [state, setState] = useState<any>(null);
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const load = async () => {
    if (!id) return;
    const data = await api.getPortal(id, token);
    setState(data);
  };

  useEffect(() => {
    load().catch((e) => setErr(e.message));
  }, [id, token]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!id || !answer.trim()) return;
    setBusy(true);
    setErr(null);
    try {
      const res = await api.postPortalAnswer(id, token, answer);
      setAnswer("");
      setState((prev: any) => ({
        ...prev,
        question_count: res.question_count,
        current_question: res.current_question,
        completed: res.completed,
      }));
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="max-w-2xl mx-auto px-4 py-12 space-y-6">
      <div className="border-b border-slate-200 dark:border-slate-800 pb-4 flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold text-slate-900 dark:text-slate-100">Technical Interview</h1>
          {state && <p className="text-xs font-mono text-slate-500">{state.display_label}</p>}
        </div>
        {state && (
          <span className="rounded bg-slate-100 dark:bg-slate-800 px-2.5 py-1 text-xs font-mono">
            Question {Math.min(state.max_questions, state.question_count + (state.completed ? 0 : 1))} of {state.max_questions}
          </span>
        )}
      </div>

      {err && (
        <div className="rounded-md border border-rose-300 dark:border-rose-800 bg-rose-50 dark:bg-rose-950/60 p-4 text-sm text-rose-800 dark:text-rose-200">
          {err}
        </div>
      )}

      {state?.completed ? (
        <div className="rounded-lg border border-emerald-300 dark:border-emerald-800 bg-emerald-50 dark:bg-emerald-950/50 p-6 text-center space-y-2">
          <CheckCircle2 className="w-8 h-8 text-emerald-600 mx-auto" />
          <h2 className="text-lg font-medium text-emerald-900 dark:text-emerald-100">Interview Completed</h2>
          <p className="text-sm text-emerald-800 dark:text-emerald-200">
            Thank you for completing your technical interview. Please notify your interviewer.
          </p>
        </div>
      ) : state?.current_question ? (
        <form onSubmit={handleSubmit} className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-6 space-y-4">
          <p className="text-base font-medium leading-relaxed text-slate-900 dark:text-slate-100">
            {state.current_question}
          </p>
          <textarea
            rows={6}
            value={answer}
            onChange={(e) => setAnswer(e.target.value)}
            placeholder="Write your technical response here in concrete detail..."
            aria-label="Your interview answer"
            className="w-full rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 p-3 text-sm"
          />
          <button
            type="submit"
            disabled={busy || !answer.trim()}
            className="inline-flex items-center gap-1.5 rounded-md bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white px-4 py-2 text-sm font-medium cursor-pointer"
          >
            <Send className="w-4 h-4" />
            <span>{busy ? "Submitting..." : "Submit answer"}</span>
          </button>
        </form>
      ) : (
        !err && <p className="text-sm text-slate-500">Loading question...</p>
      )}
    </div>
  );
}
