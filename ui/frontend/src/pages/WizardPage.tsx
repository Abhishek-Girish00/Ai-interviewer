import React, { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { AlertTriangle, CheckCircle2, Play, ShieldAlert, Loader2, XCircle } from "lucide-react";
import { api } from "../api";
import type { Candidate, Job, Settings } from "../types";

export function WizardPage({ settings }: { settings: Settings | null }) {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const presetCandidateId = searchParams.get("candidate");

  const [step, setStep] = useState(1);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [selectedJobId, setSelectedJobId] = useState("");
  const [newJdTitle, setNewJdTitle] = useState("");
  const [newJdText, setNewJdText] = useState("# Junior Python Developer\n\n## Requirements\n- Python: write clear tested scripts\n- Git: commit history cleanliness\n\n## Nice to have\n- SQLite schema design");
  const [jdPreview, setJdPreview] = useState<any>(null);

  const [candidateId, setCandidateId] = useState("");
  const [candidateLabelInput, setCandidateLabelInput] = useState("");
  const [resumeText, setResumeText] = useState("");
  const [resumePreview, setResumePreview] = useState<any>(null);
  const [resumeWarning, setResumeWarning] = useState<string | null>(null);

  const [uploadedRepos, setUploadedRepos] = useState<any[]>([]);
  const [localRepoPath, setLocalRepoPath] = useState("");
  const [repoNameInput, setRepoNameInput] = useState("");
  const [projectMappings, setProjectMappings] = useState<any[]>([]);

  const [buildOption, setBuildOption] = useState<"upload" | "manual" | "skip" | "sandbox">("skip");
  const [manualBuilds, setManualBuilds] = useState<any[]>([]);
  const [riskySandboxOptIn, setRiskySandboxOptIn] = useState(false);

  const [mode, setMode] = useState<"copilot" | "ai_only">("copilot");
  const [startingId, setStartingId] = useState<string | null>(null);
  const [startLogs, setStartLogs] = useState<string[]>([]);
  const [startElapsed, setStartElapsed] = useState(0);
  const [err, setErr] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api.listJobs(), api.listCandidates()]).then(([jbs, cnds]) => {
      setJobs(jbs);
      setCandidates(cnds);
      if (jbs.length > 0 && !selectedJobId) {
        const shared = jbs.find((j) => j.id === "job_ranking_shared") || jbs[0];
        setSelectedJobId(shared.id);
      }
      if (presetCandidateId) {
        selectExistingCandidate(presetCandidateId, jbs);
      }
    });
  }, []);

  useEffect(() => {
    if (!startingId) return;
    const t0 = Date.now();
    const timer = setInterval(() => setStartElapsed(Math.round((Date.now() - t0) / 1000)), 500);
    return () => clearInterval(timer);
  }, [startingId]);

  const selectExistingCandidate = async (cid: string, currentJobs?: Job[]) => {
    setCandidateId(cid);
    const full = await api.getCandidate(cid);
    if (full.default_job_id) setSelectedJobId(full.default_job_id);
    if (full.resume_text) {
      setResumeText(full.resume_text);
      const prev = await api.resumePreview(full.resume_text);
      setResumePreview(prev);
      const repos = full.uploads.filter((u) => u.kind === "repo").map((u) => ({
        upload_id: u.id,
        repo_name: u.meta?.repo_name || u.original_filename,
        sha256: u.sha256,
      }));
      setUploadedRepos(repos);
      const matched = await api.matchProjects(cid, prev.projects || []);
      setProjectMappings(matched);
      const bCfg = full.uploads.find((u) => u.kind === "build_config");
      if (bCfg && Array.isArray(bCfg.meta?.builds) && bCfg.meta.builds.length > 0) {
        setBuildOption("upload");
        setManualBuilds(bCfg.meta.builds);
      } else if (repos.length > 0) {
        setManualBuilds(
          repos.map((r) => ({
            repo: r.repo_name,
            command: "pytest",
            status: "success",
            exit_code: 0,
            build_log_text: "",
            run_output_text: "",
          }))
        );
      }
    }
  };

  const ensureCandidateCreated = async (): Promise<string> => {
    if (candidateId) return candidateId;
    const created = await api.createCandidate(candidateLabelInput || undefined);
    setCandidateId(created.id);
    setCandidates((prev) => [created, ...prev]);
    return created.id;
  };

  const handleSaveNewJob = async () => {
    setErr(null);
    try {
      const created = await api.createJob({
        title: newJdTitle.trim() || "Custom Job Description",
        markdown_text: newJdText,
      });
      setJobs((prev) => [created, ...prev]);
      setSelectedJobId(created.id);
      setJdPreview(created.parsed_requirements);
      setNotice(`Saved job with ${created.parsed_requirements.must_have_count} must-have and ${created.parsed_requirements.nice_to_have_count} nice-to-have requirements.`);
    } catch (e: any) {
      setErr(e.message);
    }
  };

  const handleJdFileUpload = async (file: File) => {
    const text = await file.text();
    setNewJdText(text);
    setNewJdTitle(file.name.replace(/\.(md|txt)$/i, ""));
    const parsed = await api.parseJd(text);
    setJdPreview(parsed);
  };

  const handleResumeUpload = async (kind: "resume_pdf" | "resume_text", file: File) => {
    setErr(null);
    setResumeWarning(null);
    try {
      const cid = await ensureCandidateCreated();
      const fd = new FormData();
      fd.append("kind", kind);
      fd.append("file", file);
      const res = await api.uploadArtifact(cid, fd);
      if (res.text) {
        setResumeText(res.text);
        const prev = await api.resumePreview(res.text);
        setResumePreview(prev);
        const matched = await api.matchProjects(cid, prev.projects || []);
        setProjectMappings(matched);
      }
      if (res.warning) setResumeWarning(res.warning);
    } catch (e: any) {
      setErr(e.message);
    }
  };

  const handleAnalyzeResumeText = async () => {
    setErr(null);
    try {
      const cid = await ensureCandidateCreated();
      const fd = new FormData();
      fd.append("kind", "resume_text");
      fd.append("text_content", resumeText);
      await api.uploadArtifact(cid, fd);
      const prev = await api.resumePreview(resumeText);
      setResumePreview(prev);
      const matched = await api.matchProjects(cid, prev.projects || []);
      setProjectMappings(matched);
    } catch (e: any) {
      setErr(e.message);
    }
  };

  const handleRepoUpload = async (kind: "repo_zip" | "repo_bundle" | "repo_local_path", file?: File) => {
    setErr(null);
    try {
      const cid = await ensureCandidateCreated();
      const fd = new FormData();
      fd.append("kind", kind);
      if (repoNameInput.trim()) fd.append("repo_name", repoNameInput.trim());
      if (kind === "repo_local_path") {
        fd.append("local_folder_path", localRepoPath.trim());
      } else if (file) {
        fd.append("file", file);
      }
      const res = await api.uploadArtifact(cid, fd);
      const repoEntry = { upload_id: res.upload_id, repo_name: res.meta?.repo_name || res.original_filename, sha256: res.sha256 };
      setUploadedRepos((prev) => [...prev, repoEntry]);
      const matched = await api.matchProjects(cid, resumePreview?.projects || []);
      setProjectMappings(matched);
      setNotice(`Ingested repo '${repoEntry.repo_name}' cleanly (${res.meta?.file_count ?? 0} files on main).`);
    } catch (e: any) {
      setErr(e.message);
    }
  };

  const handleRunSandboxBuild = async (repoUploadId: string, repoName: string, command: string) => {
    setErr(null);
    try {
      const res = await api.runSandboxBuild(repoUploadId, command, riskySandboxOptIn);
      setManualBuilds((prev) => {
        const rest = prev.filter((b) => b.repo !== repoName);
        return [...rest, { repo: repoName, ...res }];
      });
    } catch (e: any) {
      setErr(e.message);
    }
  };

  const handleStartInterview = async () => {
    setErr(null);
    try {
      const cid = await ensureCandidateCreated();
      const buildsPayload =
        buildOption === "skip"
          ? []
          : manualBuilds.map((b) => ({
              ...b,
              skipped: false,
            }));

      const created = await api.createInterview({
        candidate_id: cid,
        job_id: selectedJobId,
        mode,
        resume_text: resumeText || undefined,
        projects: projectMappings,
        build_results: buildsPayload,
      });

      const iid = created.interview_id;
      setStartingId(iid);
      setStartLogs(created.notices || []);

      const es = new EventSource(`/api/interviews/${iid}/events`);
      es.addEventListener("stderr", (ev: MessageEvent) => {
        const d = JSON.parse(ev.data);
        setStartLogs((prev) => [...prev.slice(-24), d.line]);
      });
      es.addEventListener("stderr_batch", (ev: MessageEvent) => {
        const d = JSON.parse(ev.data);
        setStartLogs((prev) => [...prev, ...(d.lines || [])].slice(-25));
      });
      es.addEventListener("started", () => {
        es.close();
        navigate(mode === "copilot" ? `/interviews/${iid}/copilot` : `/interviews/${iid}/ai-only`);
      });
      es.addEventListener("start_error", (ev: MessageEvent) => {
        es.close();
        const d = JSON.parse(ev.data);
        setErr(d.error || "Engine start failed.");
        setStartingId(null);
      });

      await api.startInterview(iid, false);
    } catch (e: any) {
      setErr(e.message);
      setStartingId(null);
    }
  };

  const handleCancelStart = async () => {
    if (!startingId) return;
    await api.cancelInterview(startingId);
    setStartingId(null);
    setErr("Interview start cancelled.");
  };

  const selectedJob = jobs.find((j) => j.id === selectedJobId);
  const stepTitles = [
    "1. Job description",
    "2. Candidate & resume",
    "3. Repositories",
    "4. Build results",
    "5. Interview mode",
    "6. Review & start",
  ];

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-slate-900 dark:text-slate-100">Prepare New Interview</h1>
        <p className="text-sm text-slate-600 dark:text-slate-400">
          Stage job requirements, resume, repositories, and build evidence without passing personal identity to the engine.
        </p>
      </div>

      {/* Stepper */}
      <nav aria-label="Wizard steps" className="grid grid-cols-2 sm:grid-cols-6 gap-2">
        {stepTitles.map((label, i) => {
          const n = i + 1;
          const active = step === n;
          return (
            <button
              key={label}
              type="button"
              onClick={() => setStep(n)}
              className={`rounded-md px-2.5 py-2 text-xs font-medium text-left border cursor-pointer ${
                active
                  ? "border-indigo-600 bg-indigo-50 dark:bg-indigo-950 text-indigo-800 dark:text-indigo-200"
                  : "border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-400"
              }`}
            >
              {label}
            </button>
          );
        })}
      </nav>

      {err && (
        <div className="rounded-md border border-rose-300 dark:border-rose-800 bg-rose-50 dark:bg-rose-950/60 p-3 text-sm text-rose-800 dark:text-rose-200">
          {err}
        </div>
      )}
      {notice && (
        <div className="rounded-md border border-emerald-300 dark:border-emerald-800 bg-emerald-50 dark:bg-emerald-950/60 p-3 text-sm text-emerald-800 dark:text-emerald-200">
          {notice}
        </div>
      )}

      {/* Step 1: JD */}
      {step === 1 && (
        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-4">
          <h2 className="text-lg font-medium">Step 1: Choose or Create Job Description</h2>
          <div>
            <label htmlFor="select-job" className="block text-sm font-medium mb-1">
              Saved job descriptions
            </label>
            <select
              id="select-job"
              value={selectedJobId}
              onChange={(e) => setSelectedJobId(e.target.value)}
              className="w-full rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2 text-sm"
            >
              {jobs.map((j) => (
                <option key={j.id} value={j.id}>
                  {j.title} ({j.parsed_requirements.must_have_count} must-have, {j.parsed_requirements.nice_to_have_count} nice-to-have)
                </option>
              ))}
            </select>
          </div>

          {selectedJob && (
            <div className="rounded-md bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 p-3 text-xs space-y-1">
              <div className="font-semibold">
                Parsed requirements preview: {selectedJob.parsed_requirements.must_have_count} must-have,{" "}
                {selectedJob.parsed_requirements.nice_to_have_count} nice-to-have
              </div>
              <ul className="list-disc pl-5 space-y-0.5 text-slate-700 dark:text-slate-300">
                {selectedJob.parsed_requirements.requirements.slice(0, 6).map((r) => (
                  <li key={r.id}>
                    <span className="font-mono">[{r.must_have ? "MUST" : "NICE"}]</span> {r.description}
                  </li>
                ))}
              </ul>
            </div>
          )}

          <details className="border-t border-slate-200 dark:border-slate-800 pt-4">
            <summary className="text-sm font-medium cursor-pointer text-indigo-700 dark:text-indigo-300">
              Or upload / paste a new job description
            </summary>
            <div className="mt-3 space-y-3">
              <input
                type="file"
                accept=".md,.txt"
                onChange={(e) => e.target.files?.[0] && handleJdFileUpload(e.target.files[0])}
                className="text-sm"
              />
              <input
                type="text"
                placeholder="Job title (e.g. Junior Python Engineer)"
                value={newJdTitle}
                onChange={(e) => setNewJdTitle(e.target.value)}
                className="w-full rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-1.5 text-sm"
              />
              <textarea
                rows={5}
                value={newJdText}
                onChange={(e) => setNewJdText(e.target.value)}
                className="w-full rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2 text-xs font-mono"
              />
              <button
                type="button"
                onClick={handleSaveNewJob}
                className="rounded-md bg-slate-800 dark:bg-slate-700 text-white px-3 py-1.5 text-sm cursor-pointer"
              >
                Save job description
              </button>
              {jdPreview && (
                <p className="text-xs text-emerald-700 dark:text-emerald-300">
                  Preview: {jdPreview.must_have_count} must-have, {jdPreview.nice_to_have_count} nice-to-have.
                </p>
              )}
            </div>
          </details>
        </div>
      )}

      {/* Step 2: Candidate & Resume */}
      {step === 2 && (
        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-4">
          <h2 className="text-lg font-medium">Step 2: Candidate & Resume</h2>
          <div>
            <label htmlFor="existing-cand" className="block text-sm font-medium mb-1">
              Reuse an existing candidate (or leave blank to create a new candidate)
            </label>
            <select
              id="existing-cand"
              value={candidateId}
              onChange={(e) => (e.target.value ? selectExistingCandidate(e.target.value) : setCandidateId(""))}
              className="w-full rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2 text-sm"
            >
              <option value="">-- Create new candidate --</option>
              {candidates.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.visible_name} ({c.id})
                </option>
              ))}
            </select>
          </div>

          {!candidateId && (
            <div>
              <label htmlFor="cand-name" className="block text-xs font-medium text-slate-600 dark:text-slate-400 mb-1">
                Optional real name (hidden when Blind Mode is ON; never sent to engine)
              </label>
              <input
                id="cand-name"
                type="text"
                placeholder="e.g. Candidate Alpha (optional)"
                value={candidateLabelInput}
                onChange={(e) => setCandidateLabelInput(e.target.value)}
                className="w-full rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-1.5 text-sm"
              />
            </div>
          )}

          <div className="grid sm:grid-cols-2 gap-3 pt-2">
            <label className="block rounded-md border border-dashed border-slate-300 dark:border-slate-700 p-3 text-sm cursor-pointer">
              <span className="font-medium block mb-1">Upload Resume PDF (.pdf)</span>
              <input
                type="file"
                accept=".pdf"
                onChange={(e) => e.target.files?.[0] && handleResumeUpload("resume_pdf", e.target.files[0])}
                className="text-xs"
              />
            </label>
            <label className="block rounded-md border border-dashed border-slate-300 dark:border-slate-700 p-3 text-sm cursor-pointer">
              <span className="font-medium block mb-1">Upload Resume Text (.txt / .md)</span>
              <input
                type="file"
                accept=".txt,.md"
                onChange={(e) => e.target.files?.[0] && handleResumeUpload("resume_text", e.target.files[0])}
                className="text-xs"
              />
            </label>
          </div>

          {resumeWarning && (
            <div className="rounded-md bg-amber-50 dark:bg-amber-950/60 border border-amber-300 dark:border-amber-800 px-3 py-2 text-xs text-amber-900 dark:text-amber-200">
              {resumeWarning}
            </div>
          )}

          <div>
            <div className="flex items-center justify-between mb-1">
              <label htmlFor="resume-txt-box" className="text-sm font-medium">
                Extracted / Editable Resume Text
              </label>
              <button
                type="button"
                onClick={handleAnalyzeResumeText}
                className="text-xs rounded border border-slate-300 dark:border-slate-700 px-2 py-1 hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
              >
                Save & parse projects
              </button>
            </div>
            <textarea
              id="resume-txt-box"
              rows={8}
              value={resumeText}
              onChange={(e) => setResumeText(e.target.value)}
              placeholder="Paste or edit extracted resume plain text here..."
              className={`w-full rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-2 text-xs font-mono`}
            />
          </div>

          {resumePreview && (
            <div className="rounded-md bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 p-3 text-xs space-y-1">
              <div className="font-semibold">
                Extracted {resumePreview.projects.length} project(s) — {resumePreview.header_line_count} header lines &{" "}
                {resumePreview.education_line_count} education lines will be quarantined by engine
              </div>
              {settings?.blind_mode && resumePreview.header_preview?.length > 0 && (
                <div className="text-slate-500">
                  Header block (blurred in Blind Mode): <span className="blind-blur">{resumePreview.header_preview.join(" | ")}</span>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* Step 3: Repositories */}
      {step === 3 && (
        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-4">
          <h2 className="text-lg font-medium">Step 3: Project Repositories</h2>
          <p className="text-xs text-slate-600 dark:text-slate-400">
            Repositories require a <code>main</code> branch (with history). Submodules and symlinks are blocked.
          </p>

          <div className="grid sm:grid-cols-2 gap-3">
            <label className="block rounded-md border border-dashed border-slate-300 dark:border-slate-700 p-3 text-sm">
              <span className="font-medium block mb-1">Upload .zip repository</span>
              <input
                type="file"
                accept=".zip"
                onChange={(e) => e.target.files?.[0] && handleRepoUpload("repo_zip", e.target.files[0])}
                className="text-xs"
              />
            </label>
            <label className="block rounded-md border border-dashed border-slate-300 dark:border-slate-700 p-3 text-sm">
              <span className="font-medium block mb-1">Upload .bundle git bundle</span>
              <input
                type="file"
                accept=".bundle"
                onChange={(e) => e.target.files?.[0] && handleRepoUpload("repo_bundle", e.target.files[0])}
                className="text-xs"
              />
            </label>
          </div>

          <div className="flex flex-col sm:flex-row gap-2">
            <input
              type="text"
              placeholder="Optional repo name"
              value={repoNameInput}
              onChange={(e) => setRepoNameInput(e.target.value)}
              className="rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-1.5 text-sm sm:w-44"
            />
            <input
              type="text"
              placeholder="Or local git folder path (e.g. /Users/.../my-repo)"
              value={localRepoPath}
              onChange={(e) => setLocalRepoPath(e.target.value)}
              className="flex-1 rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-1.5 text-sm font-mono"
            />
            <button
              type="button"
              onClick={() => handleRepoUpload("repo_local_path")}
              className="rounded-md bg-slate-800 dark:bg-slate-700 text-white px-3 py-1.5 text-sm cursor-pointer"
            >
              Add local path
            </button>
          </div>

          {projectMappings.length > 0 && (
            <div className="space-y-2 pt-2">
              <h3 className="text-sm font-medium">Project-to-Repository Matching</h3>
              {projectMappings.map((pm, idx) => (
                <div key={idx} className="rounded border border-slate-200 dark:border-slate-800 p-2.5 text-xs flex flex-wrap justify-between gap-2">
                  <div>
                    <span className="font-semibold">{pm.name || "Unnamed project"}</span>{" "}
                    {pm.url_hint && <span className="text-slate-500">({pm.url_hint})</span>}
                  </div>
                  <div className="font-mono">
                    {pm.repo_name ? (
                      <span className="text-emerald-700 dark:text-emerald-300">Matched -&gt; {pm.repo_name} (main)</span>
                    ) : (
                      <span className="text-amber-700 dark:text-amber-300">No repo matched yet (upload repo above)</span>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Step 4: Build results */}
      {step === 4 && (
        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-4">
          <h2 className="text-lg font-medium">Step 4: Build & Test Evidence</h2>
          <div className="flex flex-wrap gap-2">
            {[
              { id: "skip", label: "Skip build results (engine uses unknown)" },
              { id: "upload", label: "Uploaded / seeded build results" },
              { id: "manual", label: "Enter command, exit code & logs manually" },
              { id: "sandbox", label: "Run in isolated container (Risky, opt-in)" },
            ].map((opt) => (
              <button
                key={opt.id}
                type="button"
                onClick={() => setBuildOption(opt.id as any)}
                className={`rounded-md border px-3 py-1.5 text-xs font-medium cursor-pointer ${
                  buildOption === opt.id
                    ? "border-indigo-600 bg-indigo-50 dark:bg-indigo-950 text-indigo-800 dark:text-indigo-200"
                    : "border-slate-300 dark:border-slate-700"
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>

          {buildOption === "skip" && (
            <div className="rounded-md bg-amber-50 dark:bg-amber-950/50 border border-amber-300 dark:border-amber-800 p-3 text-xs text-amber-900 dark:text-amber-200">
              Note: Skipping build results omits repository build entries from <code>start</code> parameters; the engine records{" "}
              <code>build_status: "unknown"</code> and skips build-log checks.
            </div>
          )}

          {buildOption === "sandbox" && (
            <div className="space-y-3 rounded-md border border-rose-300 dark:border-rose-800 bg-rose-50/50 dark:bg-rose-950/40 p-3 text-xs">
              <div className="flex items-start gap-2 text-rose-800 dark:text-rose-200">
                <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5" />
                <div>
                  <strong>Risky optional build runner (off by default):</strong> executes candidate repository commands inside an offline Docker container (<code>--network none --cpus=1 --memory=512m --timeout=60s</code>).
                </div>
              </div>
              <label className="flex items-center gap-2 font-medium cursor-pointer">
                <input type="checkbox" checked={riskySandboxOptIn} onChange={(e) => setRiskySandboxOptIn(e.target.checked)} />
                <span>I understand the risk and opt in to run candidate code in an isolated container</span>
              </label>
              {uploadedRepos.map((r) => (
                <div key={r.upload_id} className="flex items-center gap-2">
                  <span className="font-mono">{r.repo_name}</span>
                  <button
                    type="button"
                    disabled={!riskySandboxOptIn}
                    onClick={() => handleRunSandboxBuild(r.upload_id, r.repo_name, "python3 -m compileall -q .")}
                    className="rounded bg-rose-700 disabled:opacity-50 text-white px-2.5 py-1 text-xs cursor-pointer"
                  >
                    Run compile/test in container
                  </button>
                </div>
              ))}
            </div>
          )}

          {(buildOption === "upload" || buildOption === "manual") && (
            <div className="space-y-3">
              {manualBuilds.map((b, i) => (
                <div key={i} className="rounded border border-slate-200 dark:border-slate-800 p-3 space-y-2 text-xs">
                  <div className="flex items-center gap-2">
                    <span className="font-mono font-semibold">{b.repo}</span>
                    <select
                      value={b.status}
                      onChange={(e) =>
                        setManualBuilds((prev) =>
                          prev.map((x, idx) => (idx === i ? { ...x, status: e.target.value, exit_code: e.target.value === "success" ? 0 : 1 } : x))
                        )
                      }
                      className="rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2 py-1"
                    >
                      <option value="success">success</option>
                      <option value="failure">failure</option>
                    </select>
                    <input
                      type="text"
                      value={b.command || b.build_command || ""}
                      onChange={(e) =>
                        setManualBuilds((prev) => prev.map((x, idx) => (idx === i ? { ...x, command: e.target.value } : x)))
                      }
                      placeholder="Build command"
                      className="flex-1 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2 py-1 font-mono"
                    />
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Step 5: Mode */}
      {step === 5 && (
        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-4">
          <h2 className="text-lg font-medium">Step 5: Interview Mode</h2>
          <p className="text-xs text-slate-600 dark:text-slate-400">Mode is fixed once the interview starts.</p>
          <div className="grid sm:grid-cols-2 gap-4">
            <button
              type="button"
              onClick={() => setMode("copilot")}
              className={`text-left rounded-lg border p-4 cursor-pointer ${
                mode === "copilot"
                  ? "border-indigo-600 bg-indigo-50 dark:bg-indigo-950"
                  : "border-slate-200 dark:border-slate-800"
              }`}
            >
              <div className="font-semibold text-sm">Copilot Mode (Recommended for Live Interviewers)</div>
              <p className="text-xs text-slate-600 dark:text-slate-400 mt-1">
                Interviewer asks suggested, modified, or own questions up to 10 turns while watching live verification notes.
              </p>
            </button>
            <button
              type="button"
              onClick={() => setMode("ai_only")}
              className={`text-left rounded-lg border p-4 cursor-pointer ${
                mode === "ai_only"
                  ? "border-indigo-600 bg-indigo-50 dark:bg-indigo-950"
                  : "border-slate-200 dark:border-slate-800"
              }`}
            >
              <div className="font-semibold text-sm">AI-Only Mode</div>
              <p className="text-xs text-slate-600 dark:text-slate-400 mt-1">
                Engine asks suggested questions unchanged and stops automatically once authorship is established or resolved.
              </p>
            </button>
          </div>
        </div>
      )}

      {/* Step 6: Review & Start */}
      {step === 6 && (
        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-4">
          <h2 className="text-lg font-medium">Step 6: Review Checksums & Start</h2>
          <div className="rounded-md bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 p-3 text-xs space-y-1 font-mono">
            <div>Job: {selectedJob?.title || selectedJobId}</div>
            <div>Candidate: {candidateId || "new anonymous candidate"}</div>
            <div>Mode: {mode}</div>
            <div>Matched repos: {projectMappings.filter((p) => p.repo_name).length}</div>
            <div>Build evidence option: {buildOption}</div>
            <div>Engine isolation: {settings?.engine_mode || "local"}</div>
          </div>

          {!startingId ? (
            <button
              type="button"
              onClick={handleStartInterview}
              className="inline-flex items-center gap-2 rounded-md bg-indigo-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-indigo-700 cursor-pointer"
            >
              <Play className="w-4 h-4" />
              <span>Start interview now</span>
            </button>
          ) : (
            <div className="rounded-md border border-indigo-200 dark:border-indigo-800 bg-indigo-50/70 dark:bg-indigo-950/60 p-4 space-y-3">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2 text-sm font-medium text-indigo-900 dark:text-indigo-200">
                  <Loader2 className="w-4 h-4 animate-spin" />
                  <span>Preparing interview brief, analyzing repos & verifying claims ({startElapsed}s elapsed, limit 600s)...</span>
                </div>
                <button
                  type="button"
                  onClick={handleCancelStart}
                  className="inline-flex items-center gap-1 rounded border border-rose-300 dark:border-rose-700 px-2.5 py-1 text-xs text-rose-700 dark:text-rose-200 cursor-pointer"
                >
                  <XCircle className="w-3.5 h-3.5" />
                  <span>Cancel</span>
                </button>
              </div>
              {startLogs.length > 0 && (
                <pre className="rounded bg-white dark:bg-slate-950 p-2.5 text-[11px] font-mono max-h-40 overflow-y-auto border border-slate-200 dark:border-slate-800">
                  {startLogs.join("\n")}
                </pre>
              )}
            </div>
          )}
        </div>
      )}

      <div className="flex items-center justify-between">
        <button
          type="button"
          disabled={step <= 1 || Boolean(startingId)}
          onClick={() => setStep((s) => Math.max(1, s - 1))}
          className="rounded-md border border-slate-300 dark:border-slate-700 px-3.5 py-1.5 text-sm disabled:opacity-40 cursor-pointer"
        >
          Back
        </button>
        {step < 6 && (
          <button
            type="button"
            onClick={() => setStep((s) => Math.min(6, s + 1))}
            className="rounded-md bg-slate-900 dark:bg-slate-100 text-white dark:text-slate-900 px-4 py-1.5 text-sm font-medium cursor-pointer"
          >
            Continue
          </button>
        )}
      </div>
    </div>
  );
}
