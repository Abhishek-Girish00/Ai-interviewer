import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { execSync } from "child_process";
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SCREENS_DIR = path.resolve(__dirname, "../../../docs/screens");
const STARTER_KIT_CANDS = path.resolve(__dirname, "../../../../starter-kit/candidates");
fs.mkdirSync(SCREENS_DIR, { recursive: true });

test("Step 15: reports, 6-sample final ranking, mixed-JD block, combined view, exports, settings", async ({ page, request }) => {
  const zipPath = path.join("/tmp", `six_samples_step15_${Date.now()}.zip`);
  execSync(`cd "${STARTER_KIT_CANDS}" && zip -qr "${zipPath}" candidate_01 candidate_02 candidate_03 candidate_04 candidate_05 candidate_06`);

  try {
    await page.goto("/");
    await page.locator('input[type="file"]').setInputFiles(zipPath);
    await page.getByRole("button", { name: "Start", exact: true }).click();
    await expect(page.locator("tbody td", { hasText: "Screened" })).toHaveCount(6, { timeout: 45_000 });

    const batches = await (await request.get("/api/batches")).json();
    const bid = batches.batches[0].batch_id;
    const jid = batches.batches[0].job_id;
    const cands = (await (await request.get(`/api/batches/${bid}/candidates`)).json()).candidates;

    // Interview all 6 candidates via AI-only simulated persona
    const ivIds: string[] = [];
    for (const c of cands) {
      const s = await (await request.post("/api/interviews/start", { data: { candidate_id: c.candidate_id, mode: "ai_only", answer_source: "simulated_persona" } })).json();
      const iid = s.interview.interview_id;
      ivIds.push(iid);
      for (let t = 0; t < 2; t++) {
        await request.post(`/api/interviews/${iid}/simulate-step`, { data: { persona_id: "A_genuine_fluent" } });
      }
      await request.post(`/api/interviews/${iid}/end`);
      await request.post(`/api/interviews/${iid}/report`);
    }

    // Verify mixed JD rejection
    const mixed = await request.post("/api/rankings", { data: { batch_id: bid, job_id: "android_mid", interview_ids: ivIds.slice(0, 2) } });
    expect([400, 409]).toContain(mixed.status());

    // Open Candidates & Ranking tab, rank all 6, verify reproducibility check
    await page.getByRole("button", { name: "Candidates" }).click();
    await expect(page.getByRole("heading", { name: /Candidates, Final Ranking/ })).toBeVisible();
    await page.getByRole("button", { name: "Select all" }).click();
    await page.getByRole("button", { name: /Rank selected \(6\)/ }).click();
    await expect(page.getByText(/Reproducibility check passed/)).toBeVisible({ timeout: 30_000 });
    await page.screenshot({ path: path.join(SCREENS_DIR, "ranking.png"), fullPage: true });
    expect((await new AxeBuilder({ page }).disableRules(["color-contrast"]).analyze()).violations).toEqual([]);

    // Open first Report view
    await page.getByRole("button", { name: "Report" }).first().click();
    await expect(page.getByRole("heading", { name: "Interview Report" })).toBeVisible();
    await page.screenshot({ path: path.join(SCREENS_DIR, "report.png"), fullPage: true });
    expect((await new AxeBuilder({ page }).disableRules(["color-contrast"]).analyze()).violations).toEqual([]);

    // Verify batch exports (JSON, CSV, MD)
    for (const fmt of ["json", "csv", "md"]) {
      const exp = await request.get(`/api/exports/${bid}?format=${fmt}`);
      expect(exp.status()).toBe(200);
      expect((await exp.text()).length).toBeGreaterThan(50);
    }

    // Settings screen
    await page.getByRole("button", { name: "Settings" }).click();
    await expect(page.getByRole("heading", { name: "Platform Settings" })).toBeVisible();
    await page.screenshot({ path: path.join(SCREENS_DIR, "settings.png"), fullPage: true });
    expect((await new AxeBuilder({ page }).disableRules(["color-contrast"]).analyze()).violations).toEqual([]);
  } finally {
    if (fs.existsSync(zipPath)) fs.unlinkSync(zipPath);
  }
});
