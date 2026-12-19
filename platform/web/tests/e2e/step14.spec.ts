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

test("Step 14: 10-question copilot (edited+own+block 11th+replay), AI-only persona, and portal", async ({ page, request }) => {
  const zipPath = path.join("/tmp", `c1_c4_step14_${Date.now()}.zip`);
  execSync(`cd "${STARTER_KIT_CANDS}" && zip -qr "${zipPath}" candidate_01 candidate_04`);

  try {
    await page.goto("/");
    await page.locator('input[type="file"]').setInputFiles(zipPath);
    await page.getByRole("button", { name: "Start", exact: true }).click();
    await expect(page.locator("tbody td", { hasText: "Screened" })).toHaveCount(2, { timeout: 45_000 });

    // Launch Copilot interview via UI button
    await page.getByRole("button", { name: "Interview" }).first().click();
    await expect(page.getByText("Interview (copilot)")).toBeVisible({ timeout: 15_000 });
    await expect(page.getByTestId("question-counter")).toHaveText("0 / 10");
    await page.screenshot({ path: path.join(SCREENS_DIR, "copilot.png"), fullPage: true });
    expect((await new AxeBuilder({ page }).disableRules(["color-contrast"]).analyze()).violations).toEqual([]);

    // Turn 1: Ask as suggested
    await page.getByRole("button", { name: "Mark as asked" }).click();
    await page.getByLabel("Candidate answer").fill("selfchat stores notes as JSON lines in an append-only file.");
    await page.getByRole("button", { name: "Submit answer" }).click();
    await expect(page.getByTestId("question-counter")).toHaveText("1 / 10", { timeout: 15_000 });

    // Turn 2: Edit then ask
    await page.getByRole("button", { name: "Edit then ask" }).click();
    await page.getByLabel("Question text").fill("Modified: how do you prevent partial JSONL writes from corrupting earlier notes?");
    await page.getByRole("button", { name: "Mark as asked" }).click();
    await page.getByLabel("Candidate answer").fill("Each note is flushed as a single JSONL line appended at EOF.");
    await page.getByRole("button", { name: "Submit answer" }).click();
    await expect(page.getByTestId("question-counter")).toHaveText("2 / 10", { timeout: 15_000 });

    // Turn 3: Ask my own
    await page.getByRole("button", { name: "Ask my own" }).click();
    await page.getByLabel("Question text").fill("Custom: which single unit test gives you the most confidence?");
    await page.getByRole("button", { name: "Mark as asked" }).click();
    await page.getByLabel("Candidate answer").fill("test_cli tests add, search, pin, and export end to end.");
    await page.getByRole("button", { name: "Submit answer" }).click();
    await expect(page.getByTestId("question-counter")).toHaveText("3 / 10", { timeout: 15_000 });

    // Grab interview ID from page text and finish turns 4..10 strictly following state machine, verify 11th blocked!
    const ivId = (await page.locator("p.font-mono").first().textContent())?.trim() || "";
    while (true) {
      const ivState = await (await request.get(`/api/interviews/${ivId}`)).json();
      const ivObj = ivState.interview || ivState;
      if (ivObj.question_count >= 10) break;
      if (ivObj.status === "awaiting_notes") {
        await request.post(`/api/interviews/${ivId}/notes`);
        continue;
      }
      if (ivObj.status === "awaiting_suggest") {
        await request.post(`/api/interviews/${ivId}/suggest`);
        continue;
      }
      if (ivObj.status === "awaiting_asked") {
        const q = ivObj.current_suggestion?.question || `Follow up turn ${ivObj.question_count + 1}?`;
        await request.post(`/api/interviews/${ivId}/asked`, { data: { question: q } });
        continue;
      }
      if (ivObj.status === "awaiting_record") {
        await request.post(`/api/interviews/${ivId}/record`, { data: { candidate_answer: `Concrete code answer turn ${ivObj.question_count + 1}.` } });
        continue;
      }
      break;
    }

    // 11th question must be blocked (400 or 409)
    const q11 = await request.post(`/api/interviews/${ivId}/asked`, { data: { question: "Eleventh question?" } });
    expect([400, 409]).toContain(q11.status());

    await page.reload();
    // Direct check via API replay returns identical
    const rep = await (await request.post(`/api/interviews/${ivId}/replay`)).json();
    expect(rep.identical).toBe(true);
    await request.post(`/api/interviews/${ivId}/end`);
    await request.post(`/api/interviews/${ivId}/report`);

    // AI-only simulated persona flow + Candidate Portal check
    const cands = await (await request.get("/api/batches")).json();
    const bid = cands.batches[0].batch_id;
    const rows = await (await request.get(`/api/batches/${bid}/candidates`)).json();
    const c2Id = rows.candidates[1].candidate_id;
    const aiStart = await (
      await request.post("/api/interviews/start", {
        data: { candidate_id: c2Id, mode: "ai_only", answer_source: "simulated_persona", generate_portal_token: true },
      })
    ).json();
    const aiId = aiStart.interview.interview_id;
    const token = aiStart.interview.portal_token;

    // Portal page check (clean isolated view)
    await page.goto(`/portal/${token}`);
    await expect(page.getByRole("heading", { name: "Technical Interview" })).toBeVisible();
    await expect(page.getByText("Live Notes")).toHaveCount(0);
    await expect(page.getByText("Verdict")).toHaveCount(0);
    await page.screenshot({ path: path.join(SCREENS_DIR, "portal.png"), fullPage: true });
    expect((await new AxeBuilder({ page }).disableRules(["color-contrast"]).analyze()).violations).toEqual([]);

    // Run simulated persona to completion via API (same endpoint UI button calls)
    let done = false;
    for (let i = 0; i < 12 && !done; i++) {
      const res = await (await request.post(`/api/interviews/${aiId}/simulate-step`, { data: { persona_id: "A_genuine_fluent" } })).json();
      done = Boolean(res.done) || res.interview.question_count >= 10;
    }
    const aiFinal = await (await request.get(`/api/interviews/${aiId}`)).json();
    expect((aiFinal.interview || aiFinal).simulated_flag).toBe(true);
    const aiReplay = await (await request.post(`/api/interviews/${aiId}/replay`)).json();
    expect(aiReplay.identical).toBe(true);
  } finally {
    if (fs.existsSync(zipPath)) fs.unlinkSync(zipPath);
  }
});
