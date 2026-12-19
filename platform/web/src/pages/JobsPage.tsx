import React, { useEffect, useState } from "react";
import { Search, Copy, Edit3, CheckCircle2, AlertTriangle, Sparkles, Download, Wand2 } from "lucide-react";
import { api, type JobSummary } from "../api/client";

export function JobsPage() {
  const [jobs, setJobs] = useState<JobSummary[]>([]);
  const [q, setQ] = useState("");
  const [familyFilter, setFamilyFilter] = useState("");
  const [seniorityFilter, setSeniorityFilter] = useState("");
  const [selectedJob, setSelectedJob] = useState<any>(null);
  const [editMode, setEditMode] = useState(false);
  const [editMarkdown, setEditMarkdown] = useState("");
  const [editTitle, setEditTitle] = useState("");
  const [checkerInput, setCheckerInput] = useState("");
  const [checkResult, setCheckResult] = useState<any>(null);
  const [convertTitle, setConvertTitle] = useState("Converted Role");
  const [convertResult, setConvertResult] = useState<any>(null);
  const [resumeMatchInput, setResumeMatchInput] = useState("");
  const [matches, setMatches] = useState<any[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const loadJobs = async () => {
    try {
      const data = await api.listJobs({ q, family: familyFilter, seniority: seniorityFilter });
      const list = Array.isArray(data) ? data : data.jobs || [];
      setJobs(list);
      if (list.length > 0 && !selectedJob) {
        await selectJob(list[0].job_id);
      }
      setErr(null);
    } catch (e: any) {
      setErr(e.message);
    }
  };

  const selectJob = async (jobId: string) => {
    try {
      const detail = await api.getJob(jobId);
      setSelectedJob(detail);
      setEditMarkdown(detail.markdown_text || "");
      setEditTitle(detail.title || "");
      setEditMode(false);
    } catch (e: any) {
      setErr(e.message);
    }
  };

  useEffect(() => {
    loadJobs();
  }, [q, familyFilter, seniorityFilter]);

  const handleDuplicate = async () => {
    if (!selectedJob) return;
    setErr(null);
    try {
      const newId = `${selectedJob.job_id}_copy_${Math.floor(Date.now() / 1000) % 10000}`;
      await api.duplicateJob(selectedJob.job_id, newId, `${selectedJob.title} (Copy)`);
      setNotice(`Duplicated job as ${newId}`);
      await loadJobs();
      await selectJob(newId);
    } catch (e: any) {
      setErr(e.message);
    }
  };

  const handleSaveEdit = async () => {
    if (!selectedJob) return;
    setErr(null);
    try {
      const updated = await api.editJob(selectedJob.job_id, {
        title: editTitle,
        family: selectedJob.family,
        seniority: selectedJob.seniority,
        technologies: selectedJob.technologies || [],
        markdown_text: editMarkdown,
      });
      setSelectedJob(updated);
      setEditMode(false);
      setNotice(`Saved version ${updated.version ?? ""}`);
      await loadJobs();
    } catch (e: any) {
      setErr(e.message);
    }
  };

  const handleCheck = async () => {
    setErr(null);
    try {
      setCheckResult(await api.checkJob(checkerInput));
    } catch (e: any) {
      setErr(e.message);
    }
  };

  const handleConvert = async () => {
    setErr(null);
    try {
      setConvertResult(await api.convertJob(checkerInput, convertTitle));
    } catch (e: any) {
      setErr(e.message);
    }
  };

  const handleMatch = async () => {
    setErr(null);
    try {
      const res = await api.matchJobs({ resume_text: resumeMatchInput, top_k: 3 });
      setMatches(res.matches || []);
    } catch (e: any) {
      setErr(e.message);
    }
  };

  const families = Array.from(new Set(jobs.map((j) => j.family))).sort();
  const seniorities = Array.from(new Set(jobs.map((j) => j.seniority))).sort();

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold">Job Description Library</h1>
          <p className="text-sm text-slate-600 dark:text-slate-400">
            Browse 24+ engine-parseable job descriptions, inspect exact requirements, check/convert free-form text, and match resumes.
          </p>
        </div>
      </div>

      {err && (
        <div role="alert" className="rounded-md border border-rose-300 dark:border-rose-800 bg-rose-50 dark:bg-rose-950/60 p-3 text-sm text-rose-800 dark:text-rose-200">
          {err}
        </div>
      )}
      {notice && (
        <div className="rounded-md border border-emerald-300 dark:border-emerald-800 bg-emerald-50 dark:bg-emerald-950/60 p-3 text-sm text-emerald-800 dark:text-emerald-200">
          {notice}
        </div>
      )}

      {/* Search & Filters */}
      <div className="grid grid-cols-1 md:grid-cols-4 gap-3 rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4">
        <div className="md:col-span-2 relative">
          <label htmlFor="jd-search" className="sr-only">Search job descriptions</label>
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
          <input
            id="jd-search"
            type="search"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search title, role, or technology..."
            className="w-full rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 pl-9 pr-3 py-1.5 text-sm"
          />
        </div>
        <div>
          <label htmlFor="jd-family" className="sr-only">Filter by family</label>
          <select
            id="jd-family"
            value={familyFilter}
            onChange={(e) => setFamilyFilter(e.target.value)}
            className="w-full rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5 text-sm"
          >
            <option value="">All families</option>
            {families.map((f) => (
              <option key={f} value={f}>{f}</option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="jd-seniority" className="sr-only">Filter by seniority</label>
          <select
            id="jd-seniority"
            value={seniorityFilter}
            onChange={(e) => setSeniorityFilter(e.target.value)}
            className="w-full rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-2.5 py-1.5 text-sm"
          >
            <option value="">All seniorities</option>
            {seniorities.map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </select>
        </div>
      </div>

      {/* Main split */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
        <div
          tabIndex={0}
          aria-label="Job descriptions list"
          className="lg:col-span-5 rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 divide-y divide-slate-200 dark:divide-slate-800 max-h-[540px] overflow-y-auto"
        >
          {jobs.map((j) => (
            <button
              key={j.job_id}
              type="button"
              onClick={() => selectJob(j.job_id)}
              className={`w-full text-left p-3.5 hover:bg-slate-50 dark:hover:bg-slate-800/50 transition-colors ${
                selectedJob?.job_id === j.job_id ? "bg-indigo-50/70 dark:bg-indigo-950/50" : ""
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-medium text-sm text-slate-900 dark:text-slate-100">{j.title}</span>
                <span className="text-[11px] font-mono rounded bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 capitalize">{j.seniority}</span>
              </div>
              <div className="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-slate-500">
                <span>{j.family}</span>
                <span>•</span>
                <span>v{j.version}</span>
                {(j.technologies || []).slice(0, 4).map((t) => (
                  <span key={t} className="rounded bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 font-mono text-[10px]">
                    {t}
                  </span>
                ))}
              </div>
            </button>
          ))}
        </div>

        <div className="lg:col-span-7 rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-4">
          {selectedJob ? (
            <>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h2 className="text-lg font-semibold">{selectedJob.title}</h2>
                  <p className="text-xs font-mono text-slate-500">
                    {selectedJob.job_id} • {selectedJob.family} • {selectedJob.seniority} • v{selectedJob.version} • sha {(selectedJob.sha256 || "").slice(0, 10)}
                  </p>
                </div>
                <div className="flex items-center gap-2 text-xs">
                  <button
                    type="button"
                    onClick={handleDuplicate}
                    className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1.5 hover:bg-slate-50 dark:hover:bg-slate-800"
                  >
                    <Copy className="w-3.5 h-3.5" />
                    <span>Duplicate</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setEditMode((m) => !m)}
                    className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1.5 hover:bg-slate-50 dark:hover:bg-slate-800"
                  >
                    <Edit3 className="w-3.5 h-3.5" />
                    <span>{editMode ? "Cancel edit" : "Edit"}</span>
                  </button>
                  <a
                    href={api.exportJobUrl(selectedJob.job_id)}
                    download={`${selectedJob.job_id}.md`}
                    className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-700 px-2.5 py-1.5 hover:bg-slate-50 dark:hover:bg-slate-800"
                  >
                    <Download className="w-3.5 h-3.5" />
                    <span>Export</span>
                  </a>
                </div>
              </div>

              {editMode ? (
                <div className="space-y-3">
                  <label htmlFor="edit-jd-title" className="block text-xs font-medium">Title</label>
                  <input
                    id="edit-jd-title"
                    value={editTitle}
                    onChange={(e) => setEditTitle(e.target.value)}
                    className="w-full rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-1.5 text-sm"
                  />
                  <label htmlFor="edit-jd-md" className="block text-xs font-medium">Markdown</label>
                  <textarea
                    id="edit-jd-md"
                    rows={12}
                    value={editMarkdown}
                    onChange={(e) => setEditMarkdown(e.target.value)}
                    className="w-full rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 p-3 text-xs font-mono"
                  />
                  <button
                    type="button"
                    onClick={handleSaveEdit}
                    className="rounded bg-indigo-600 hover:bg-indigo-700 text-white px-4 py-1.5 text-sm font-medium"
                  >
                    Save new version
                  </button>
                </div>
              ) : (
                <div className="space-y-3">
                  <div className="rounded-md bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 p-3">
                    <div className="text-xs font-semibold mb-2">
                      Engine-parsed requirements:{" "}
                      {(selectedJob.requirements || []).filter((r: any) => r.must_have).length} must-have,{" "}
                      {(selectedJob.requirements || []).filter((r: any) => !r.must_have).length} nice-to-have
                    </div>
                    <ul className="space-y-1 text-xs">
                      {(selectedJob.requirements || []).map((r: any) => (
                        <li key={r.id} className="flex items-start gap-2">
                          <span className={`shrink-0 rounded px-1.5 py-0.5 font-mono text-[10px] ${
                            r.must_have
                              ? "bg-indigo-100 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-200"
                              : "bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                          }`}>
                            {r.must_have ? "MUST" : "NICE"}
                          </span>
                          <span>{r.text}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                </div>
              )}
            </>
          ) : (
            <p className="text-sm text-slate-500">Select a job description to preview parsed requirements.</p>
          )}
        </div>
      </div>

      {/* Checker / Converter & Matcher */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-3">
          <h2 className="text-base font-semibold flex items-center gap-2">
            <Wand2 className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
            <span>JD Vagueness Checker &amp; Converter</span>
          </h2>
          <label htmlFor="checker-title" className="block text-xs font-medium">Converted title</label>
          <input
            id="checker-title"
            value={convertTitle}
            onChange={(e) => setConvertTitle(e.target.value)}
            className="w-full rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 px-3 py-1.5 text-sm"
          />
          <label htmlFor="checker-input" className="block text-xs font-medium">Paste raw or markdown job description</label>
          <textarea
            id="checker-input"
            rows={5}
            value={checkerInput}
            onChange={(e) => setCheckerInput(e.target.value)}
            placeholder="Paste rough job notes to check clarity or convert into engine format..."
            className="w-full rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 p-2.5 text-xs font-mono"
          />
          <div className="flex gap-2">
            <button type="button" onClick={handleCheck} className="rounded border border-slate-300 dark:border-slate-700 px-3 py-1.5 text-xs font-medium">
              Check vagueness
            </button>
            <button type="button" onClick={handleConvert} className="rounded bg-indigo-600 text-white px-3 py-1.5 text-xs font-medium">
              Convert to engine format
            </button>
          </div>
          {checkResult && (
            <div className={`rounded p-3 text-xs border ${checkResult.ok ? "bg-emerald-50 dark:bg-emerald-950/50 border-emerald-300 dark:border-emerald-800" : "bg-amber-50 dark:bg-amber-950/50 border-amber-300 dark:border-amber-800"}`}>
              <div className="flex items-center gap-1.5 font-semibold">
                {checkResult.ok ? <CheckCircle2 className="w-4 h-4 text-emerald-600" /> : <AlertTriangle className="w-4 h-4 text-amber-600" />}
                <span>{checkResult.ok ? "Parseable & concrete" : "Needs clearer requirements"}</span>
              </div>
              <pre className="mt-1 whitespace-pre-wrap font-mono text-[11px]">{JSON.stringify(checkResult, null, 2)}</pre>
            </div>
          )}
          {convertResult && (
            <pre className="rounded bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 p-3 text-[11px] font-mono whitespace-pre-wrap max-h-56 overflow-y-auto">
              {convertResult.markdown_text || JSON.stringify(convertResult, null, 2)}
            </pre>
          )}
        </div>

        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 space-y-3">
          <h2 className="text-base font-semibold flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
            <span>Resume-to-JD Matcher (Top 3 Suggestions)</span>
          </h2>
          <label htmlFor="match-input" className="block text-xs font-medium">Paste skills/project summary text</label>
          <textarea
            id="match-input"
            rows={5}
            value={resumeMatchInput}
            onChange={(e) => setResumeMatchInput(e.target.value)}
            placeholder="e.g. C++ matrix multiplication benchmark, LRU cache simulator, pool allocator, Python NetworkX..."
            className="w-full rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 p-2.5 text-xs font-mono"
          />
          <button type="button" onClick={handleMatch} className="rounded bg-indigo-600 text-white px-3 py-1.5 text-xs font-medium">
            Suggest matching jobs
          </button>
          {matches.length > 0 && (
            <div className="space-y-2 pt-1">
              {matches.map((m, idx) => (
                <div key={m.id || m.job_id || idx} className="rounded border border-slate-200 dark:border-slate-800 p-2.5 text-xs">
                  <div className="flex justify-between font-semibold">
                    <span>{m.title}</span>
                    <span className="font-mono">score {Number(m.score ?? 0).toFixed(2)}</span>
                  </div>
                  <div className="text-slate-500 mt-0.5">Matching terms: {(m.matched_terms || m.matching_terms || []).join(", ") || "—"}</div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
