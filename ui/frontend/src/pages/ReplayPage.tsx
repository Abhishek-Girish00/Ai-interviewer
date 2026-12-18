import React, { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { History, CheckCircle2, AlertTriangle, Download } from "lucide-react";
import { api } from "../api";
import { EvidenceChip } from "../components/EvidenceDrawer";
import type { EvidenceRef, Interview } from "../types";

export function ReplayPage({
  onOpenEvidence,
}: {
  onOpenEvidence: (interviewId: string, ev: EvidenceRef) => void;
}) {
  const { id } = useParams<{ id: string }>();
  const [interview, setInterview] = useState<Interview | null>(null);
  const [replayRes, setReplayRes] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (!id) return;
    api.getInterview(id).then(setInterview).catch((e) => setErr(e.message));
  }, [id]);

  const handleExactReplay = async () => {
    if (!id) return;
    setBusy(true);
    setErr(null);
    try {
      const res = await api.replay(id);
      setReplayRes(res);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  if (!interview) return <div className="p-6 text-sm">Loading transcript &amp; replay view...</div>;

  return (
    <div className="max-w-4xl mx-auto space-y-5">
      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">Transcript &amp; Exact Replay — {interview.visible_name}</h1>
          <p className="text-xs font-mono text-slate-500">
            Checksum: {interview.replay_checksum || "pending report"} • Turns: {interview.turns?.length || 0}
          </p>
        </div>
        <div className="flex items-center gap-2 text-xs">
          <a
            href={`/api/interviews/${interview.id}/export?format=json`}
            download={`transcript-${interview.id}.json`}
            className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-3 py-1.5"
          >
            <Download className="w-3.5 h-3.5" />
            <span>Download transcript JSON</span>
          </a>
          <button
            type="button"
            disabled={busy}
            onClick={handleExactReplay}
            className="inline-flex items-center gap-1.5 rounded bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white px-3 py-1.5 font-medium cursor-pointer"
          >
            <History className="w-3.5 h-3.5" />
            <span>{busy ? "Replaying..." : "Exact replay"}</span>
          </button>
        </div>
      </div>

      {err && (
        <div className="rounded-md bg-rose-50 dark:bg-rose-950/60 border border-rose-300 dark:border-rose-800 p-3 text-sm text-rose-800 dark:text-rose-200">
          {err}
        </div>
      )}

      {replayRes && (
        <div
          className={`rounded-lg border p-4 text-sm ${
            replayRes.identical
              ? "border-emerald-300 dark:border-emerald-800 bg-emerald-50 dark:bg-emerald-950/60 text-emerald-900 dark:text-emerald-100"
              : "border-rose-300 dark:border-rose-800 bg-rose-50 dark:bg-rose-950/60 text-rose-900 dark:text-rose-100"
          }`}
        >
          <div className="flex items-center gap-2 font-semibold">
            {replayRes.identical ? <CheckCircle2 className="w-4 h-4" /> : <AlertTriangle className="w-4 h-4" />}
            <span>
              Replay result: {replayRes.identical ? "identical" : `differed (${replayRes.diffs?.length || 0} step diff)`} across{" "}
              {replayRes.event_count} protocol events
            </span>
          </div>
          <div className="text-xs font-mono mt-1">Checksum: {replayRes.replay_checksum}</div>
        </div>
      )}

      <div className="space-y-4">
        {(interview.turns || []).map((t) => (
          <div key={t.turn} className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-2.5">
            <div className="flex items-center justify-between text-xs">
              <span className="font-semibold">Turn {t.turn}</span>
              <span className="font-mono rounded bg-slate-100 dark:bg-slate-800 px-2 py-0.5">origin: {t.origin}</span>
            </div>
            <div className="text-sm font-medium text-slate-900 dark:text-slate-100">Q: {t.question}</div>
            <div className="rounded bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 p-2.5 text-sm text-slate-800 dark:text-slate-200 whitespace-pre-wrap">
              {t.answer || <span className="italic text-slate-400">(empty answer)</span>}
            </div>
            {t.feedback && (
              <div className="text-xs text-slate-600 dark:text-slate-400 space-y-1">
                <div>
                  <strong>Assessment:</strong> {t.feedback.assessment}
                </div>
                {t.feedback.evidence && (
                  <div className="flex flex-wrap gap-1">
                    {t.feedback.evidence.map((ev, j) => (
                      <EvidenceChip key={j} ev={ev} interviewId={interview.id} onOpen={onOpenEvidence} />
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
