import React, { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Bot, ExternalLink, Pause, Play, Send, FileCheck, User, Cpu } from "lucide-react";
import { api } from "../api";
import type { Interview, Settings, Suggestion } from "../types";

export function AiOnlyPage({ settings }: { settings: Settings | null }) {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();

  const [interview, setInterview] = useState<Interview | null>(null);
  const [driver, setDriver] = useState<"human" | "persona" | "script" | "ollama">("human");
  const [persona, setPersona] = useState("fluent");
  const [scriptText, setScriptText] = useState(
    "Turn 1 sample answer with concrete module details.\nTurn 2 sample answer covering tests and invariants."
  );
  const [manualAnswer, setManualAnswer] = useState("");
  const [suggestion, setSuggestion] = useState<Suggestion | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const load = async () => {
    if (!id) return;
    const iv = await api.getInterview(id);
    setInterview(iv);
    if (iv.status === "finished") {
      navigate(`/interviews/${id}/report`);
      return;
    }
    if (!iv.protocol_state?.last_suggestion && iv.protocol_state?.started && iv.question_count < 10) {
      const sRes = await api.aiOnlyStep(id, { driver: "human" });
      if (sRes.done) {
        navigate(`/interviews/${id}/report`);
        return;
      }
      setSuggestion(sRes.suggestion);
    } else if (iv.protocol_state?.last_suggestion) {
      setSuggestion(iv.protocol_state.last_suggestion);
    } else if (iv.status === "created") {
      const sRes = await api.aiOnlyStep(id, { driver: "human" });
      setSuggestion(sRes.suggestion);
      const updated = await api.getInterview(id);
      setInterview(updated);
    }
  };

  useEffect(() => {
    load().catch((e) => setErr(e.message));
  }, [id]);

  const handleManualStep = async () => {
    if (!id) return;
    setBusy(true);
    setErr(null);
    try {
      const res = await api.aiOnlyStep(id, { answer: manualAnswer, driver: "human" });
      setManualAnswer("");
      if (res.done) {
        navigate(`/interviews/${id}/report`);
        return;
      }
      setSuggestion(res.suggestion);
      await load();
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleRunSimulated = async () => {
    if (!id) return;
    setBusy(true);
    setErr(null);
    try {
      const script_answers =
        driver === "script" ? scriptText.split("\n").map((s) => s.trim()).filter(Boolean) : undefined;
      await api.aiOnlyAuto(id, {
        driver: driver === "human" ? "persona" : driver,
        persona,
        script_answers,
        max_turns: 10,
      });
      navigate(`/interviews/${id}/report`);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handlePauseResume = async () => {
    if (!id || !interview) return;
    setBusy(true);
    try {
      if (interview.status === "paused") await api.resumeInterview(id);
      else await api.pauseInterview(id);
      await load();
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  if (!interview) return <div className="p-6 text-sm">Loading AI-only driver...</div>;

  const portalUrl = interview.portal_token
    ? `${window.location.origin}/portal/${interview.id}?token=${encodeURIComponent(interview.portal_token)}`
    : null;

  return (
    <div className="max-w-4xl mx-auto space-y-5">
      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-lg font-semibold">{interview.visible_name} — AI-Only Mode</h1>
            <span className="rounded bg-slate-100 dark:bg-slate-800 px-2 py-0.5 text-xs font-mono">
              {interview.question_count} / 10 turns
            </span>
            {Boolean(interview.simulated) && (
              <span className="rounded bg-purple-100 dark:bg-purple-950 text-purple-800 dark:text-purple-200 px-2 py-0.5 text-xs font-mono">
                SIMULATED
              </span>
            )}
          </div>
          <p className="text-xs text-slate-500">
            Questions are asked verbatim from the engine and cannot be altered. Stopping decision belongs strictly to the engine.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handlePauseResume}
            disabled={busy}
            className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1.5 text-xs cursor-pointer"
          >
            {interview.status === "paused" ? <Play className="w-3.5 h-3.5" /> : <Pause className="w-3.5 h-3.5" />}
            <span>{interview.status === "paused" ? "Resume" : "Pause"}</span>
          </button>
          <button
            type="button"
            onClick={async () => {
              if (!id) return;
              await api.report(id);
              navigate(`/interviews/${id}/report`);
            }}
            className="inline-flex items-center gap-1 rounded bg-emerald-600 text-white px-3 py-1.5 text-xs font-medium cursor-pointer"
          >
            <FileCheck className="w-3.5 h-3.5" />
            <span>Stop &amp; report</span>
          </button>
        </div>
      </div>

      {err && (
        <div className="rounded-md bg-rose-50 dark:bg-rose-950/60 border border-rose-300 dark:border-rose-800 p-3 text-sm text-rose-800 dark:text-rose-200">
          {err}
        </div>
      )}

      {/* Answer Source selector */}
      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-4">
        <h2 className="text-sm font-semibold">Answer Source</h2>
        <div className="grid sm:grid-cols-3 gap-3 text-xs">
          <button
            type="button"
            onClick={() => setDriver("human")}
            className={`rounded-md border p-3 text-left cursor-pointer ${
              driver === "human" ? "border-indigo-600 bg-indigo-50 dark:bg-indigo-950" : "border-slate-200 dark:border-slate-800"
            }`}
          >
            <div className="flex items-center gap-1.5 font-semibold mb-1">
              <User className="w-4 h-4" />
              <span>Human candidate (Manual / Portal)</span>
            </div>
            <p className="text-slate-600 dark:text-slate-400">Type candidate answers step-by-step or hand over the clean Candidate Portal.</p>
          </button>
          <button
            type="button"
            onClick={() => setDriver("persona")}
            className={`rounded-md border p-3 text-left cursor-pointer ${
              driver === "persona" || driver === "script"
                ? "border-purple-600 bg-purple-50 dark:bg-purple-950"
                : "border-slate-200 dark:border-slate-800"
            }`}
          >
            <div className="flex items-center gap-1.5 font-semibold mb-1">
              <Bot className="w-4 h-4" />
              <span>Simulated Candidate Testing</span>
            </div>
            <p className="text-slate-600 dark:text-slate-400">Automated persona or scripted candidate for QA (clearly tagged SIMULATED).</p>
          </button>
          <button
            type="button"
            disabled={!settings?.ollama_enabled}
            onClick={() => setDriver("ollama")}
            className={`rounded-md border p-3 text-left cursor-pointer disabled:opacity-50 ${
              driver === "ollama" ? "border-purple-600 bg-purple-50 dark:bg-purple-950" : "border-slate-200 dark:border-slate-800"
            }`}
          >
            <div className="flex items-center gap-1.5 font-semibold mb-1">
              <Cpu className="w-4 h-4" />
              <span>Local Ollama ({settings?.ollama_enabled ? "ON" : "OFF in Settings"})</span>
            </div>
            <p className="text-slate-600 dark:text-slate-400">Optional local model simulator ({settings?.ollama_model}); off by default.</p>
          </button>
        </div>

        {driver === "human" && portalUrl && (
          <div className="rounded bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 p-3 flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="truncate font-mono text-slate-700 dark:text-slate-300">Portal URL: {portalUrl}</div>
            <Link
              to={`/portal/${interview.id}?token=${encodeURIComponent(interview.portal_token || "")}`}
              className="inline-flex items-center gap-1 rounded bg-slate-900 dark:bg-slate-100 text-white dark:text-slate-900 px-2.5 py-1 font-medium"
            >
              <ExternalLink className="w-3.5 h-3.5" />
              <span>Hand screen to candidate</span>
            </Link>
          </div>
        )}

        {(driver === "persona" || driver === "script" || driver === "ollama") && (
          <div className="rounded border border-purple-200 dark:border-purple-800 bg-purple-50/40 dark:bg-purple-950/30 p-3 space-y-3 text-xs">
            <div className="flex flex-wrap items-center gap-3">
              <label className="font-medium">
                Mode:
                <select
                  value={driver}
                  onChange={(e) => setDriver(e.target.value as any)}
                  className="ml-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2 py-1"
                >
                  <option value="persona">Persona simulator</option>
                  <option value="script">JSON / Line Script</option>
                  {settings?.ollama_enabled && <option value="ollama">Local Ollama ({settings.ollama_model})</option>}
                </select>
              </label>

              {driver === "persona" && (
                <label className="font-medium">
                  Persona:
                  <select
                    value={persona}
                    onChange={(e) => setPersona(e.target.value)}
                    className="ml-2 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2 py-1"
                  >
                    <option value="fluent">Genuine Fluent</option>
                    <option value="terse">Genuine Terse</option>
                    <option value="non_native">Genuine Non-Native</option>
                    <option value="bluffer">Generic / Bluffer</option>
                    <option value="copy_question">Copies Question Verbatim</option>
                  </select>
                </label>
              )}
            </div>

            {driver === "script" && (
              <textarea
                rows={4}
                value={scriptText}
                onChange={(e) => setScriptText(e.target.value)}
                className="w-full rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 p-2 font-mono text-xs"
              />
            )}

            <button
              type="button"
              disabled={busy}
              onClick={handleRunSimulated}
              className="rounded bg-purple-700 hover:bg-purple-800 disabled:opacity-50 text-white px-4 py-2 font-medium cursor-pointer"
            >
              {busy ? "Running simulated interview..." : "Run full simulated AI-only interview"}
            </button>
          </div>
        )}
      </div>

      {/* Active question & Manual step */}
      {driver === "human" && suggestion?.question && (
        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-3">
          <div className="text-xs font-mono text-slate-500 uppercase">Current AI-Only Question (Immutable)</div>
          <p className="text-base font-medium text-slate-900 dark:text-slate-100">{suggestion.question}</p>
          <textarea
            rows={4}
            value={manualAnswer}
            onChange={(e) => setManualAnswer(e.target.value)}
            placeholder="Enter candidate's answer..."
            aria-label="Manual candidate answer"
            className="w-full rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 p-3 text-sm"
          />
          <button
            type="button"
            disabled={busy}
            onClick={handleManualStep}
            className="inline-flex items-center gap-1.5 rounded-md bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white px-4 py-2 text-sm font-medium cursor-pointer"
          >
            <Send className="w-4 h-4" />
            <span>Submit answer &amp; advance</span>
          </button>
        </div>
      )}

      {/* Turn log preview */}
      {(interview.turns?.length ?? 0) > 0 && (
        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-3">
          <h3 className="text-sm font-semibold">Completed Turns ({interview.turns?.length})</h3>
          {interview.turns?.map((t) => (
            <div key={t.turn} className="border-t border-slate-100 dark:border-slate-800 pt-2 text-xs space-y-1">
              <div className="font-semibold">Q{t.turn}: {t.question}</div>
              <div className="text-slate-700 dark:text-slate-300">A: {t.answer}</div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
