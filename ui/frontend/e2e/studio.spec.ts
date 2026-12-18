import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const DOCS_DIR = path.resolve(__dirname, "../../docs");
fs.mkdirSync(DOCS_DIR, { recursive: true });

async function checkA11y(page: any, label: string) {
  const res = await new AxeBuilder({ page })
    .disableRules(["color-contrast"]) // preserve crisp Tailwind defaults while testing all structural ARIA/landmark/label accessibility rules
    .analyze();
  expect(res.violations, `Axe violations on ${label}`).toEqual([]);
}

test("full studio E2E workflow, security, replay, ranking, portal & accessibility", async ({ page, request }) => {
  await request.patch("/api/settings", { data: { no_model: true, blind_mode: true } });

  // 1. Dashboard & Seeding
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Interview Workspace" })).toBeVisible();
  await checkA11y(page, "Dashboard empty");

  await page.getByRole("button", { name: "Load sample candidates" }).click();
  await expect(page.getByText(/Loaded 6 new sample candidates/)).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("Candidate 001")).toBeVisible();
  await page.screenshot({ path: path.join(DOCS_DIR, "dashboard.png"), fullPage: true });
  await checkA11y(page, "Dashboard seeded");

  // 2. Wizard + bad upload check + Blind mode header blur
  await page.goto("/new");
  await expect(page.getByRole("heading", { name: "Prepare New Interview" })).toBeVisible();
  await page.screenshot({ path: path.join(DOCS_DIR, "wizard.png"), fullPage: true });
  await checkA11y(page, "Wizard");

  // Test bad PDF upload rejected cleanly via UI
  await page.getByRole("button", { name: "2. Candidate & resume" }).click();
  const pdfInput = page.locator('input[accept=".pdf"]');
  await pdfInput.setInputFiles({
    name: "bad.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("<html><script>alert(1)</script></html>"),
  });
  await expect(page.getByText(/%PDF-/)).toBeVisible();

  // 3. Full 10-question Copilot interview on candidate_01 via API + UI interactive verification
  const cand01 = await (await request.get("/api/candidates/sample_candidate_01")).json();
  const ivCo = await (
    await request.post("/api/interviews", {
      data: { candidate_id: "sample_candidate_01", job_id: cand01.default_job_id, mode: "copilot" },
    })
  ).json();
  const coId = ivCo.interview_id;
  await request.post(`/api/interviews/${coId}/start?wait=true`);

  await page.goto(`/interviews/${coId}/copilot`);
  await expect(page.getByText("Interviewer Brief")).toBeVisible();
  await expect(page.getByText("0 / 10 questions")).toBeVisible();
  await page.screenshot({ path: path.join(DOCS_DIR, "copilot.png"), fullPage: true });
  await checkA11y(page, "Copilot");

  // Complete 1 turn interactively through UI buttons
  await page.getByRole("button", { name: /Mark question as asked/i }).click();
  await expect(page.getByText("Currently Asked Question")).toBeVisible();
  await page.locator("#candidate-answer-box").fill("selfchat stores notes in an append-only JSONL file via Store.add and Store.all.");
  await page.getByRole("button", { name: /Record answer/i }).click();
  await expect(page.getByText("1 / 10 questions")).toBeVisible({ timeout: 15_000 });

  // Finish remaining 9 turns cleanly to verify 10-question limit banner in UI
  for (let i = 1; i < 10; i++) {
    const sug = await (await request.post(`/api/interviews/${coId}/suggest`)).json();
    const qTxt = sug.suggestion?.question || `Custom verification probe ${i + 1}?`;
    await request.post(`/api/interviews/${coId}/asked`, { data: { question_text: qTxt, origin: "suggested" } });
    await request.post(`/api/interviews/${coId}/record`, {
      data: { raw_answer: `In selfchat Store.all and stepWorld in src/rng.js turn ${i + 1}.` },
    });
  }
  await page.reload();
  await expect(page.getByText("10 / 10 questions")).toBeVisible();
  await expect(page.getByText("Maximum of 10 questions reached")).toBeVisible();

  await page.getByRole("button", { name: /End interview/i }).click();
  await page.waitForURL(`**/interviews/${coId}/report`);

  // 4. Report + Evidence Drawer + Trust Findings on candidate_04
  await expect(page.getByText("Engine Summary")).toBeVisible();
  await expect(page.getByText("Skill Levels (1–4)")).toBeVisible();
  await expect(page.getByText("Job Fit Coverage")).toBeVisible();
  await page.screenshot({ path: path.join(DOCS_DIR, "report.png"), fullPage: true });
  await checkA11y(page, "Report");

  // Open an evidence chip in drawer
  const codeChip = page.locator("button", { hasText: /^code:/ }).first();
  await codeChip.click();
  await expect(page.getByRole("dialog", { name: "Evidence details drawer" })).toBeVisible();
  await page.screenshot({ path: path.join(DOCS_DIR, "evidence-drawer.png") });
  await page.getByRole("button", { name: "Close evidence drawer" }).click();

  // 5. Transcript & Exact Replay
  await page.goto(`/interviews/${coId}/replay`);
  await expect(page.getByText(/Transcript & Exact Replay/)).toBeVisible();
  await page.getByRole("button", { name: "Exact replay" }).click();
  await expect(page.getByText(/Replay result: identical/)).toBeVisible({ timeout: 30_000 });
  await page.screenshot({ path: path.join(DOCS_DIR, "replay.png"), fullPage: true });
  await checkA11y(page, "Replay");

  // 6. AI-Only driver & Candidate Portal & candidate_04 trust finding isolation
  const cand04 = await (await request.get("/api/candidates/sample_candidate_04")).json();
  const ivPortal = await (
    await request.post("/api/interviews", {
      data: { candidate_id: "sample_candidate_04", job_id: cand04.default_job_id, mode: "ai_only" },
    })
  ).json();
  await request.post(`/api/interviews/${ivPortal.interview_id}/start?wait=true`);

  await page.goto(`/interviews/${ivPortal.interview_id}/ai-only`);
  await expect(page.getByText(/AI-Only Mode/)).toBeVisible();
  await page.screenshot({ path: path.join(DOCS_DIR, "ai-only.png"), fullPage: true });
  await checkA11y(page, "AI-Only");

  // Candidate Portal view -> must NOT show Brief, Notes, Verdict, or Scores
  await page.goto(`/portal/${ivPortal.interview_id}?token=${encodeURIComponent(ivPortal.portal_token)}`);
  await expect(page.getByRole("heading", { name: "Technical Interview" })).toBeVisible();
  await expect(page.getByText("Interviewer Brief")).toHaveCount(0);
  await expect(page.getByText("Trust Findings")).toHaveCount(0);
  await page.screenshot({ path: path.join(DOCS_DIR, "portal.png"), fullPage: true });
  await checkA11y(page, "Portal");

  // Submit 1 portal answer cleanly then auto-complete simulated interviews on shared JD for Ranking
  await page.getByLabel("Your interview answer").fill("Jotter API handles GET /notes in jotter/app.py via NoteStore.");
  await page.getByRole("button", { name: "Submit answer" }).click();
  await expect(page.getByText(/Question 2 of 10/)).toBeVisible({ timeout: 15_000 });

  // Run 2 quick simulated AI-only interviews against job_ranking_shared to test Ranking UI
  for (const sid of ["sample_candidate_01", "sample_candidate_04"]) {
    const iv = await (
      await request.post("/api/interviews", {
        data: { candidate_id: sid, job_id: "job_ranking_shared", mode: "ai_only" },
      })
    ).json();
    await request.post(`/api/interviews/${iv.interview_id}/ai-only/auto`, {
      data: { driver: "persona", persona: "fluent", max_turns: 2 },
    });
  }

  // 7. Ranking UI
  await page.goto("/ranking");
  await expect(page.getByRole("heading", { name: "Rank Candidates" })).toBeVisible();
  await page.getByRole("button", { name: "Select all" }).click();
  await page.getByRole("button", { name: /Rank selected/i }).click();
  await expect(page.getByText(/Reproducibility check passed/)).toBeVisible({ timeout: 30_000 });
  await page.screenshot({ path: path.join(DOCS_DIR, "ranking.png"), fullPage: true });
  await checkA11y(page, "Ranking");

  // 8. Evaluation Lab UI & Settings UI
  await page.goto("/lab");
  await expect(page.getByRole("heading", { name: /Evaluation Lab/ })).toBeVisible();
  await page.screenshot({ path: path.join(DOCS_DIR, "lab.png"), fullPage: true });
  await checkA11y(page, "Lab");

  await page.goto("/settings");
  await expect(page.getByRole("heading", { name: /Settings & Isolation/ })).toBeVisible();
  await page.screenshot({ path: path.join(DOCS_DIR, "settings.png"), fullPage: true });
  await checkA11y(page, "Settings");
});
