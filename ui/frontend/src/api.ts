import type { EvidenceRef, Interview, Job, Candidate, Settings } from "./types";

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (body?.detail) {
        msg = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
      }
    } catch {
      // ignore json parse error
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => req<{ ok: boolean; app_version: string; engine_version?: string; model_hash?: string; settings: Settings }>("/api/health"),
  getSettings: () => req<Settings>("/api/settings"),
  patchSettings: (data: Partial<Settings>) =>
    req<Settings>("/api/settings", { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) }),
  seed: () => req<{ seeded_candidates: number; created_jobs: number; sample_ids: string[] }>("/api/seed", { method: "POST" }),

  listJobs: () => req<Job[]>("/api/jobs"),
  createJob: (data: { title: string; markdown_text: string; filename?: string }) =>
    req<Job>("/api/jobs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) }),
  parseJd: (markdown_text: string) =>
    req<Job["parsed_requirements"]>("/api/jd/parse", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ markdown_text }),
    }),

  listCandidates: () => req<Candidate[]>("/api/candidates"),
  createCandidate: (real_name?: string) =>
    req<Candidate>("/api/candidates", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ real_name: real_name || null }),
    }),
  getCandidate: (id: string) => req<Candidate>(`/api/candidates/${id}`),
  deleteCandidate: (id: string) => req<{ deleted: boolean }>(`/api/candidates/${id}`, { method: "DELETE" }),

  uploadArtifact: async (candidateId: string, formData: FormData) => {
    const res = await fetch(`/api/candidates/${candidateId}/uploads`, { method: "POST", body: formData });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(err.detail || res.statusText);
    }
    return res.json();
  },
  resumePreview: (resume_text: string) =>
    req<{ header_line_count: number; header_preview: string[]; education_line_count: number; projects: any[] }>("/api/resume/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ resume_text }),
    }),
  matchProjects: (candidate_id: string, resume_projects: any[]) =>
    req<any[]>("/api/projects/match", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ candidate_id, resume_projects }),
    }),
  runSandboxBuild: (upload_id: string, command: string, allow_risky_sandbox: boolean) =>
    req<{ command: string; status: string; exit_code: number; build_log_text: string; run_output_text: string }>("/api/builds/sandbox", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ upload_id, command, allow_risky_sandbox }),
    }),

  listInterviews: (params?: Record<string, string>) => {
    const qs = params ? new URLSearchParams(Object.entries(params).filter(([, v]) => Boolean(v))).toString() : "";
    return req<Interview[]>(`/api/interviews${qs ? `?${qs}` : ""}`);
  },
  createInterview: (payload: {
    candidate_id: string;
    job_id: string;
    mode: "copilot" | "ai_only";
    resume_text?: string;
    projects?: any[];
    build_results?: any[];
    answer_source?: string;
    simulated?: boolean;
  }) =>
    req<{ interview_id: string; portal_token?: string; notices: string[] }>("/api/interviews", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  getInterview: (id: string) => req<Interview>(`/api/interviews/${id}`),
  startInterview: (id: string, wait = false) =>
    req<{ status: string; brief?: any }>(`/api/interviews/${id}/start?wait=${wait}`, { method: "POST" }),
  cancelInterview: (id: string) => req<{ status: string }>(`/api/interviews/${id}/cancel`, { method: "POST" }),
  pauseInterview: (id: string) => req<{ status: string }>(`/api/interviews/${id}/pause`, { method: "POST" }),
  resumeInterview: (id: string) => req<{ status: string }>(`/api/interviews/${id}/resume`, { method: "POST" }),

  suggest: (id: string) => req<{ suggestion: any; elapsed_ms: number }>(`/api/interviews/${id}/suggest`, { method: "POST" }),
  asked: (id: string, question_text: string, origin: string) =>
    req<{ asked: any; elapsed_ms: number; sanitized_notice?: string }>(`/api/interviews/${id}/asked`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question_text, origin }),
    }),
  record: (id: string, raw_answer: string) =>
    req<{ feedback: any; notes: any; question_count: number; sanitized_notice?: string }>(`/api/interviews/${id}/record`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ raw_answer }),
    }),
  notes: (id: string) => req<{ notes: any }>(`/api/interviews/${id}/notes`, { method: "POST" }),
  report: (id: string) =>
    req<{ report: any; validation_errors: string[]; replay_checksum: string; cached: boolean }>(`/api/interviews/${id}/report`, {
      method: "POST",
    }),
  replay: (id: string) =>
    req<{ interview_id: string; identical: boolean; event_count: number; diffs: any[]; replay_checksum: string }>(`/api/interviews/${id}/replay`, {
      method: "POST",
    }),

  aiOnlyStep: (id: string, payload: { answer?: string; driver?: string; persona?: string }) =>
    req<any>(`/api/interviews/${id}/ai-only/step`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  aiOnlyAuto: (id: string, payload: { driver: string; persona?: string; script_answers?: string[]; max_turns?: number }) =>
    req<any>(`/api/interviews/${id}/ai-only/auto`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  getPortal: (id: string, token: string) =>
    req<{ interview_id: string; display_label: string; status: string; question_count: number; max_questions: number; current_question: string | null; completed: boolean }>(
      `/api/portal/${id}?token=${encodeURIComponent(token)}`
    ),
  postPortalAnswer: (id: string, token: string, answer: string) =>
    req<{ accepted: boolean; completed: boolean; question_count: number; current_question: string | null }>(
      `/api/portal/${id}/answer?token=${encodeURIComponent(token)}`,
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ answer }) }
    ),

  resolveEvidence: (interview_id: string, ev: EvidenceRef) => {
    const body: Record<string, any> = { interview_id, kind: ev.type };
    if (ev.type === "code") {
      body.repo = ev.repo;
      body.file = ev.path;
      body.lines = [ev.start_line, ev.end_line];
    } else if (ev.type === "commit") {
      body.repo = ev.repo;
      body.sha = ev.commit;
    } else if (ev.type === "build") {
      body.repo = ev.repo;
      body.quote = ev.quote;
    } else if (ev.type === "answer") {
      body.turn = ev.turn;
      body.quote = ev.quote;
    } else if (ev.type === "resume" || ev.type === "job_description") {
      body.quote = ev.quote;
    }
    return req<any>("/api/evidence/resolve", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  },

  listRankings: () => req<any[]>("/api/rankings"),
  rank: (job_id: string, interview_ids: string[]) =>
    req<any>("/api/rank", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ job_id, interview_ids }),
    }),

  listLabRuns: () => req<any[]>("/api/lab/runs"),
  runLab: (suite: "scorers" | "attacks" | "redteam") =>
    req<any>("/api/lab/run", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ suite }) }),
};
