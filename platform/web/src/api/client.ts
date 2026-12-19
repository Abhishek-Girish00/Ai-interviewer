async function jsonFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (body?.detail) {
        msg = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
      }
    } catch {
      // ignore non-JSON body
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export interface PlatformSettings {
  blind_mode: boolean;
  network_fetch_enabled: boolean;
  sandbox_build_enabled: boolean;
  allowed_hosts: string[];
  retention_days: number;
}

export interface JobRequirement {
  id: string;
  text: string;
  must_have: boolean;
  rule?: string;
  weight?: number;
}

export interface JobSummary {
  job_id: string;
  title: string;
  family: string;
  seniority: string;
  technologies: string[];
  version: number;
  sha256: string;
  markdown_text?: string;
  requirements?: JobRequirement[];
}

export interface BatchSummary {
  id: string;
  job_id: string | null;
  auto_assign: boolean;
  mode: string;
  status: string;
  created_at: number;
  counts?: Record<string, number>;
}

export interface CandidateRow {
  id: string;
  batch_id: string;
  display_label: string;
  visible_name?: string;
  real_name?: string | null;
  stage: string;
  state: string;
  status: string;
  job_id?: string | null;
  error_message?: string | null;
  manual_override?: boolean;
  repos?: any[];
  extracted_profile?: any;
  brief?: any;
  priority_entry?: any;
  build_results?: any[];
  screening_signals?: any;
}

export const api = {
  health: () => jsonFetch<any>("/api/health"),
  getSettings: () => jsonFetch<PlatformSettings>("/api/settings"),
  updateSettings: (patch: Partial<PlatformSettings>) =>
    jsonFetch<PlatformSettings>("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    }),

  // Optional Bonus: Vague JD checker & public GitHub candidate sourcing
  bonusAnalyzeJd: (jd_markdown: string) =>
    jsonFetch<{
      is_vague: boolean;
      reason: string;
      concrete_signal_count: number;
      signals_found: { skills_tools: string[]; seniority: string[]; domain: string[] };
      must_have: Array<{ id: string; requirement: string; rule: string }>;
      good_to_have: Array<{ id: string; requirement: string; rule: string }>;
    }>("/api/bonus/analyze-jd", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ jd_markdown }),
    }),
  bonusSourceCandidates: (jd_markdown: string, allow_network: boolean, max_users = 5) =>
    jsonFetch<{
      status: string;
      reason?: string;
      terms_note?: string;
      must_have?: Array<{ id: string; requirement: string; rule: string }>;
      good_to_have?: Array<{ id: string; requirement: string; rule: string }>;
      verified_candidates: Array<{
        handle: string;
        profile_url: string;
        verified_signals: string[];
        matching_repos: Array<{ name: string; url: string; signals: string[] }>;
      }>;
    }>("/api/bonus/source", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ jd_markdown, allow_network, max_users }),
    }),

  // Job library
  listJobs: (params?: { q?: string; family?: string; seniority?: string; technology?: string }) => {
    const qs = new URLSearchParams(
      Object.entries(params || {}).filter(([, v]) => v != null && v !== "") as Array<[string, string]>
    ).toString();
    return jsonFetch<{ jobs?: JobSummary[] } | JobSummary[]>(`/api/jobs${qs ? `?${qs}` : ""}`);
  },
  getJob: (jobId: string) => jsonFetch<any>(`/api/jobs/${encodeURIComponent(jobId)}`),
  checkJob: (markdown_text: string) =>
    jsonFetch<any>("/api/jobs/check", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ markdown_text }),
    }),
  convertJob: (raw_text: string, title: string) =>
    jsonFetch<any>("/api/jobs/convert", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ raw_text, title }),
    }),
  matchJobs: (payload: { resume_text?: string; candidate_id?: string; top_k?: number }) =>
    jsonFetch<any>("/api/jobs/match", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  duplicateJob: (jobId: string, new_job_id: string, new_title: string) =>
    jsonFetch<any>(`/api/jobs/${encodeURIComponent(jobId)}/duplicate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ new_job_id, new_title }),
    }),
  editJob: (
    jobId: string,
    payload: { title: string; family: string; seniority: string; technologies: string[]; markdown_text: string }
  ) =>
    jsonFetch<any>(`/api/jobs/${encodeURIComponent(jobId)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  importJob: (payload: {
    job_id: string;
    title: string;
    family: string;
    seniority: string;
    technologies: string[];
    markdown_text: string;
  }) =>
    jsonFetch<any>("/api/jobs/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  exportJobUrl: (jobId: string) => `/api/jobs/${encodeURIComponent(jobId)}/export`,

  // Batches
  listBatches: () => jsonFetch<any>("/api/batches"),
  createBatch: (payload: { job_id: string | null; auto_assign: boolean; mode: "copilot" | "ai_only" }) =>
    jsonFetch<any>("/api/batches", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  getBatch: (batchId: string) => jsonFetch<any>(`/api/batches/${encodeURIComponent(batchId)}`),
  uploadBatchFiles: async (batchId: string, files: File[], relativePaths?: string[]) => {
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f));
    if (relativePaths && relativePaths.length === files.length) {
      relativePaths.forEach((rp) => fd.append("relative_paths", rp));
    }
    const res = await fetch(`/api/batches/${encodeURIComponent(batchId)}/uploads`, { method: "POST", body: fd });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      throw new Error(typeof err.detail === "string" ? err.detail : JSON.stringify(err.detail));
    }
    return res.json();
  },
  startBatch: (batchId: string) => jsonFetch<any>(`/api/batches/${encodeURIComponent(batchId)}/start`, { method: "POST" }),
  pauseBatch: (batchId: string) => jsonFetch<any>(`/api/batches/${encodeURIComponent(batchId)}/pause`, { method: "POST" }),
  resumeBatch: (batchId: string) => jsonFetch<any>(`/api/batches/${encodeURIComponent(batchId)}/resume`, { method: "POST" }),
  cancelBatch: (batchId: string) => jsonFetch<any>(`/api/batches/${encodeURIComponent(batchId)}/cancel`, { method: "POST" }),
  retryFailed: (batchId: string) => jsonFetch<any>(`/api/batches/${encodeURIComponent(batchId)}/retry-failed`, { method: "POST" }),
  listBatchCandidates: (batchId: string) => jsonFetch<any>(`/api/batches/${encodeURIComponent(batchId)}/candidates`),
  getBatchPriority: (batchId: string) => jsonFetch<any>(`/api/batches/${encodeURIComponent(batchId)}/priority`),
  getBatchObservations: (batchId: string) => jsonFetch<any>(`/api/batches/${encodeURIComponent(batchId)}/observations`),
  createBulkLinks: (batchId: string, payload: { candidate_ids?: string[]; mode?: string; top_k?: number; ttl_hours?: number }) =>
    jsonFetch<any>(`/api/batches/${encodeURIComponent(batchId)}/candidate-links`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  // Candidates
  getCandidate: (candidateId: string) => jsonFetch<any>(`/api/candidates/${encodeURIComponent(candidateId)}`),
  retryCandidate: (candidateId: string) => jsonFetch<any>(`/api/candidates/${encodeURIComponent(candidateId)}/retry`, { method: "POST" }),
  deleteCandidate: (candidateId: string) => jsonFetch<any>(`/api/candidates/${encodeURIComponent(candidateId)}`, { method: "DELETE" }),
  overrideCandidate: (candidateId: string, payload: { actor: string; field_path: string; new_value: any; reason: string }) =>
    jsonFetch<any>(`/api/candidates/${encodeURIComponent(candidateId)}/overrides`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  // Evidence (server-side only; zero host paths sent from browser)
  evidenceCode: (p: { candidate_id: string; repo: string; file: string; start_line?: number; end_line?: number; quote?: string }) =>
    jsonFetch<any>(`/api/evidence/code?${new URLSearchParams(Object.entries(p).filter(([, v]) => v != null).map(([k, v]) => [k, String(v)]))}`),
  evidenceCommit: (p: { candidate_id: string; repo: string; commit_sha: string }) =>
    jsonFetch<any>(`/api/evidence/commit?${new URLSearchParams(p)}`),
  evidenceBuild: (p: { candidate_id: string; repo: string; quote?: string }) =>
    jsonFetch<any>(`/api/evidence/build?${new URLSearchParams(Object.entries(p).filter(([, v]) => v != null).map(([k, v]) => [k, String(v)]))}`),
  evidenceAnswer: (p: { interview_id: string; turn: number; quote?: string }) =>
    jsonFetch<any>(`/api/evidence/answer?${new URLSearchParams(Object.entries(p).filter(([, v]) => v != null).map(([k, v]) => [k, String(v)]))}`),
  evidenceResume: (p: { candidate_id: string; line?: number; quote?: string }) =>
    jsonFetch<any>(`/api/evidence/resume?${new URLSearchParams(Object.entries(p).filter(([, v]) => v != null).map(([k, v]) => [k, String(v)]))}`),
  evidenceJd: (p: { job_id: string; quote?: string }) =>
    jsonFetch<any>(`/api/evidence/job_description?${new URLSearchParams(Object.entries(p).filter(([, v]) => v != null).map(([k, v]) => [k, String(v)]))}`),

  // Interviews
  listInterviews: () => jsonFetch<any>("/api/interviews"),
  getPersonas: () => jsonFetch<any>("/api/personas"),
  startInterview: (payload: {
    candidate_id: string;
    mode: "copilot" | "ai_only";
    answer_source?: string;
    generate_portal_token?: boolean;
    ttl_hours?: number;
  }) =>
    jsonFetch<any>("/api/interviews/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  getInterview: (id: string) => jsonFetch<any>(`/api/interviews/${encodeURIComponent(id)}`),
  suggest: (id: string) => jsonFetch<any>(`/api/interviews/${encodeURIComponent(id)}/suggest`, { method: "POST" }),
  asked: (id: string, question: string) =>
    jsonFetch<any>(`/api/interviews/${encodeURIComponent(id)}/asked`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
    }),
  record: (id: string, candidate_answer: string) =>
    jsonFetch<any>(`/api/interviews/${encodeURIComponent(id)}/record`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ candidate_answer }),
    }),
  notes: (id: string) => jsonFetch<any>(`/api/interviews/${encodeURIComponent(id)}/notes`, { method: "POST" }),
  endInterview: (id: string) => jsonFetch<any>(`/api/interviews/${encodeURIComponent(id)}/end`, { method: "POST" }),
  report: (id: string) => jsonFetch<any>(`/api/interviews/${encodeURIComponent(id)}/report`, { method: "POST" }),
  pauseInterview: (id: string) => jsonFetch<any>(`/api/interviews/${encodeURIComponent(id)}/pause`, { method: "POST" }),
  resumeInterview: (id: string) => jsonFetch<any>(`/api/interviews/${encodeURIComponent(id)}/resume`, { method: "POST" }),
  replayInterview: (id: string) => jsonFetch<any>(`/api/interviews/${encodeURIComponent(id)}/replay`, { method: "POST" }),
  simulateStep: (id: string, payload: { persona_id?: string; scripted_answer?: string; question_override?: string }) =>
    jsonFetch<any>(`/api/interviews/${encodeURIComponent(id)}/simulate-step`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  // Candidate portal
  portalState: (token: string) => jsonFetch<any>(`/api/portal/${encodeURIComponent(token)}`),
  portalAnswer: (token: string, candidate_answer: string) =>
    jsonFetch<any>(`/api/portal/${encodeURIComponent(token)}/answer`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ candidate_answer }),
    }),

  // Final Ranking
  runRanking: (payload: { batch_id?: string; job_id: string; interview_ids: string[] }) =>
    jsonFetch<any>("/api/rankings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  combinedView: (batch_id: string, job_id?: string) =>
    jsonFetch<any>(`/api/rankings/combined?${new URLSearchParams(job_id ? { batch_id, job_id } : { batch_id })}`),
};
