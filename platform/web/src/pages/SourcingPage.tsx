import React, { useState } from "react";
import { Compass, CheckCircle2, AlertTriangle, Globe, ExternalLink, Search } from "lucide-react";
import { api } from "../api/client";

const VAGUE_EXAMPLE = `We need a rockstar engineer who learns fast, works well in a team, and ships great products.`;

const CONCRETE_EXAMPLE = `# Junior Backend Engineer (Python)

## Must have
- Python: build and test HTTP APIs using FastAPI or Flask
- SQL: design relational schemas in PostgreSQL or SQLite
- Testing: write automated unit tests with pytest or unittest

## Nice to have
- Docker: containerize services for local development
- Git: clean commit history and code review workflow`;

export function SourcingPage() {
  const [jdText, setJdText] = useState(CONCRETE_EXAMPLE);
  const [allowNetwork, setAllowNetwork] = useState(false);
  const [maxUsers, setMaxUsers] = useState(5);
  const [analysis, setAnalysis] = useState<any>(null);
  const [sourcingRes, setSourcingRes] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const handleAnalyze = async () => {
    setErr(null);
    setSourcingRes(null);
    setBusy(true);
    try {
      setAnalysis(await api.bonusAnalyzeJd(jdText));
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleSource = async () => {
    setErr(null);
    setBusy(true);
    try {
      const res = await api.bonusSourceCandidates(jdText, allowNetwork, maxUsers);
      setSourcingRes(res);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold flex items-center gap-2">
            <Compass className="w-6 h-6 text-indigo-600 dark:text-indigo-400" />
            <span>Candidate Sourcing (Optional Bonus)</span>
          </h1>
          <p className="text-sm text-slate-600 dark:text-slate-400 mt-1">
            Check if a job description is specific enough, extract requirements, and optionally search &amp; verify public GitHub profiles.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => {
              setJdText(VAGUE_EXAMPLE);
              setAnalysis(null);
              setSourcingRes(null);
            }}
            className="rounded-md border border-slate-300 dark:border-slate-700 px-3 py-1.5 text-xs font-medium hover:bg-slate-100 dark:hover:bg-slate-800"
          >
            Load vague example
          </button>
          <button
            type="button"
            onClick={() => {
              setJdText(CONCRETE_EXAMPLE);
              setAnalysis(null);
              setSourcingRes(null);
            }}
            className="rounded-md border border-slate-300 dark:border-slate-700 px-3 py-1.5 text-xs font-medium hover:bg-slate-100 dark:hover:bg-slate-800"
          >
            Load concrete example
          </button>
        </div>
      </div>

      <div className="rounded-md border border-amber-300 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/40 p-3.5 text-xs text-amber-900 dark:text-amber-200 flex items-start gap-2">
        <Globe className="w-4 h-4 shrink-0 mt-0.5" />
        <span>
          Strictly separate from offline interviews &amp; ranking. <strong>Check JD</strong> runs 100% offline.{" "}
          <strong>Search &amp; verify on GitHub</strong> queries public GitHub REST API endpoints only when you opt in below.
        </span>
      </div>

      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-4">
        <label htmlFor="bonus-jd" className="block text-sm font-medium">
          Job description (Markdown or plain text)
        </label>
        <textarea
          id="bonus-jd"
          rows={9}
          value={jdText}
          onChange={(e) => setJdText(e.target.value)}
          className="w-full rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 p-3 text-sm font-mono"
        />

        <div className="flex flex-wrap items-center justify-between gap-4">
          <label className="inline-flex items-center gap-2 text-xs text-slate-700 dark:text-slate-300">
            <input
              type="checkbox"
              checked={allowNetwork}
              onChange={(e) => setAllowNetwork(e.target.checked)}
            />
            <span>I allow this request to query the public GitHub API</span>
          </label>

          <div className="flex items-center gap-2">
            <label htmlFor="bonus-max" className="text-xs text-slate-600 dark:text-slate-400">
              Max profiles
            </label>
            <input
              id="bonus-max"
              type="number"
              min={1}
              max={10}
              value={maxUsers}
              onChange={(e) => setMaxUsers(Number(e.target.value))}
              className="w-16 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2 py-1 text-xs"
            />
            <button
              type="button"
              disabled={busy}
              onClick={handleAnalyze}
              className="inline-flex items-center gap-1.5 rounded-md border border-indigo-600 text-indigo-700 dark:text-indigo-300 px-3.5 py-2 text-sm font-medium hover:bg-indigo-50 dark:hover:bg-indigo-950 disabled:opacity-50"
            >
              <CheckCircle2 className="w-4 h-4" />
              Check JD (offline)
            </button>
            <button
              type="button"
              disabled={busy || !allowNetwork}
              onClick={handleSource}
              className="inline-flex items-center gap-1.5 rounded-md bg-indigo-600 text-white px-3.5 py-2 text-sm font-medium hover:bg-indigo-700 disabled:opacity-50"
            >
              <Search className="w-4 h-4" />
              Search &amp; verify on GitHub
            </button>
          </div>
        </div>
      </div>

      {err && (
        <div role="alert" className="rounded-md border border-rose-300 bg-rose-50 dark:bg-rose-950/40 p-3 text-xs text-rose-800 dark:text-rose-200">
          {err}
        </div>
      )}

      {analysis && (
        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-3">
          <div className="flex items-center gap-2 font-medium text-sm">
            {analysis.is_vague ? (
              <>
                <AlertTriangle className="w-4 h-4 text-amber-600" />
                <span className="text-amber-800 dark:text-amber-300">Refused — too vague</span>
              </>
            ) : (
              <>
                <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                <span className="text-emerald-800 dark:text-emerald-300">Accepted — concrete requirements extracted</span>
              </>
            )}
          </div>
          <p className="text-xs text-slate-600 dark:text-slate-400">{analysis.reason}</p>

          <div className="flex flex-wrap gap-2 text-xs">
            {(analysis.signals_found?.skills_tools || []).map((s: string) => (
              <span key={`sk-${s}`} className="rounded bg-indigo-50 dark:bg-indigo-950 text-indigo-700 dark:text-indigo-300 px-2 py-0.5">
                skill: {s}
              </span>
            ))}
            {(analysis.signals_found?.seniority || []).map((s: string) => (
              <span key={`se-${s}`} className="rounded bg-slate-100 dark:bg-slate-800 px-2 py-0.5">
                level: {s}
              </span>
            ))}
            {(analysis.signals_found?.domain || []).map((s: string) => (
              <span key={`do-${s}`} className="rounded bg-emerald-50 dark:bg-emerald-950 text-emerald-700 dark:text-emerald-300 px-2 py-0.5">
                domain: {s}
              </span>
            ))}
          </div>

          {!analysis.is_vague && (
            <div className="grid sm:grid-cols-2 gap-4 pt-2 text-xs">
              <div>
                <h2 className="font-semibold mb-1">Must-have ({analysis.must_have?.length || 0})</h2>
                <ul className="list-disc pl-4 space-y-1 text-slate-700 dark:text-slate-300">
                  {(analysis.must_have || []).map((m: any) => (
                    <li key={m.id}>{m.requirement}</li>
                  ))}
                </ul>
              </div>
              <div>
                <h2 className="font-semibold mb-1">Good-to-have ({analysis.good_to_have?.length || 0})</h2>
                <ul className="list-disc pl-4 space-y-1 text-slate-700 dark:text-slate-300">
                  {(analysis.good_to_have || []).map((g: any) => (
                    <li key={g.id}>{g.requirement}</li>
                  ))}
                </ul>
              </div>
            </div>
          )}
        </div>
      )}

      {sourcingRes && (
        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-4">
          <div className="flex items-center justify-between gap-2">
            <h2 className="font-semibold text-sm">
              Sourcing results — status: <span className="font-mono">{sourcingRes.status}</span>
            </h2>
            {sourcingRes.terms_note && (
              <span className="text-[11px] text-slate-500">{sourcingRes.terms_note}</span>
            )}
          </div>
          {sourcingRes.reason && <p className="text-xs text-slate-600 dark:text-slate-400">{sourcingRes.reason}</p>}

          {(sourcingRes.verified_candidates || []).length === 0 ? (
            <p className="text-xs text-slate-500">No verified public GitHub profiles matched with &ge;2 concrete signals.</p>
          ) : (
            <div className="grid gap-3">
              {sourcingRes.verified_candidates.map((cand: any) => (
                <div key={cand.handle} className="rounded-md border border-slate-200 dark:border-slate-800 p-4 space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <a
                      href={cand.profile_url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 font-semibold text-sm text-indigo-600 dark:text-indigo-400 hover:underline"
                    >
                      @{cand.handle}
                      <ExternalLink className="w-3.5 h-3.5" />
                    </a>
                    <span className="text-[11px] text-emerald-700 dark:text-emerald-300 font-medium">
                      {cand.verified_signals.length} verified signals
                    </span>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {cand.verified_signals.map((sig: string) => (
                      <span key={sig} className="rounded bg-slate-100 dark:bg-slate-800 px-2 py-0.5 text-[11px] font-mono">
                        {sig}
                      </span>
                    ))}
                  </div>
                  <ul className="space-y-1 text-xs pt-1">
                    {cand.matching_repos.map((r: any) => (
                      <li key={r.url} className="flex items-center gap-2">
                        <a
                          href={r.url}
                          target="_blank"
                          rel="noreferrer"
                          className="text-indigo-600 dark:text-indigo-400 hover:underline font-medium"
                        >
                          {r.name}
                        </a>
                        <span className="text-slate-500">({r.signals.join(", ")})</span>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
