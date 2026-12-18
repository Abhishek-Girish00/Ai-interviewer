export type EvidenceRef =
  | { type: "code"; repo: string; path: string; start_line: number; end_line: number }
  | { type: "commit"; repo: string; commit: string }
  | { type: "build"; repo: string; quote?: string }
  | { type: "answer"; turn: number; quote: string }
  | { type: "resume"; quote: string }
  | { type: "job_description"; quote: string };

export interface Settings {
  blind_mode: boolean;
  engine_mode: "local" | "docker";
  docker_image: string;
  no_model: boolean;
  workers: number;
  lan_enabled: boolean;
  ollama_enabled: boolean;
  ollama_model: string;
  retention_days: number;
}

export interface Job {
  id: string;
  title: string;
  source_filename: string;
  markdown_text: string;
  parsed_requirements: {
    requirements: Array<{
      id: string;
      title: string;
      description: string;
      must_have: boolean;
      extraction_rule: string;
    }>;
    total: number;
    must_have_count: number;
    nice_to_have_count: number;
  };
  created_at: number;
}

export interface UploadItem {
  id: string;
  candidate_id: string;
  kind: string;
  original_filename: string;
  sha256: string;
  size: number;
  meta: Record<string, any>;
}

export interface Candidate {
  id: string;
  display_label: string;
  visible_name: string;
  real_name: string | null;
  uploads: UploadItem[];
  resume_text?: string;
  default_job_id?: string | null;
  created_at: number;
}

export interface NoteEntry {
  text: string;
  evidence?: EvidenceRef[];
}

export interface LiveNotes {
  verified: NoteEntry[];
  contradicted: NoteEntry[];
  unclear: NoteEntry[];
}

export interface BriefProject {
  name: string;
  repo: string;
  overview: string;
  relevance: string;
  build_status: string;
  claims: Array<{
    claim: string;
    status: "verified" | "contradicted" | "unverified";
    evidence?: EvidenceRef[];
  }>;
  statements?: Array<{
    text: string;
    evidence?: EvidenceRef[];
  }>;
}

export interface Brief {
  summary: string;
  projects: BriefProject[];
  plan: Array<{
    step?: number;
    area?: string;
    topic?: string;
    focus?: string;
    goal?: string;
    max_turns?: number;
  }>;
}

export interface Suggestion {
  question: string | null;
  reason?: string;
  area?: string;
  project?: string;
  evidence?: EvidenceRef[];
  answer_key_hint?: string;
}

export interface Feedback {
  assessment: string;
  follow_up?: string | null;
  evidence?: EvidenceRef[];
}

export interface TurnItem {
  turn: number;
  question_id?: string | null;
  question: string;
  origin: string;
  answer: string;
  feedback?: Feedback;
  notes?: LiveNotes | null;
}

export interface ReportData {
  verdict: "Author" | "Inconclusive" | "Not Author";
  summary: string;
  evidence?: EvidenceRef[];
  skills: Record<string, { level: number | null; evidence: EvidenceRef[] }>;
  job_fit: Array<{ requirement: string; level: number | null; evidence: EvidenceRef[] }>;
  projects: Array<{ name: string; repo: string; verdict: string; evidence?: EvidenceRef[] }>;
  heuristics: Array<{ name: string; value: any; note?: string; interpretation?: string }>;
  trust_findings?: string[];
  version?: string;
  schema_version?: string;
}

export interface Interview {
  id: string;
  candidate_id: string;
  job_id: string;
  job_title: string;
  display_label: string;
  visible_name: string;
  real_name: string | null;
  mode: "copilot" | "ai_only";
  status: string;
  engine_mode: string;
  engine_version?: string | null;
  model_hash?: string | null;
  answer_source: string;
  simulated: number | boolean;
  portal_token?: string | null;
  question_count: number;
  verdict?: string | null;
  stop_reason?: string | null;
  error_message?: string | null;
  brief?: Brief | null;
  notes?: LiveNotes | null;
  turns?: TurnItem[];
  protocol_state?: {
    started: boolean;
    answered_count: number;
    pending_asked: { question_text: string; origin: string } | null;
    last_suggestion: Suggestion | null;
  };
  report?: ReportData | null;
  replay_checksum?: string | null;
  validation_errors?: string[];
  project_names?: string[];
  created_at: number;
  started_at?: number | null;
  finished_at?: number | null;
}
