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

test("Step 13: batch 6 samples, candidate drawer, all evidence types, zero broken chips", async ({ page }) => {
  const zipPath = path.join("/tmp", `six_samples_step13_${Date.now()}.zip`);
  execSync(`cd "${STARTER_KIT_CANDS}" && zip -qr "${zipPath}" candidate_01 candidate_02 candidate_03 candidate_04 candidate_05 candidate_06`);

  try {
    await page.goto("/");
    await expect(page.getByRole("heading", { name: /Batches & Interview Priority/ })).toBeVisible();
    await page.locator('input[type="file"]').setInputFiles(zipPath);
    await page.getByRole("button", { name: "Start", exact: true }).click();

    await expect(page.locator("tbody tr")).toHaveCount(6, { timeout: 25_000 });
    await expect(page.locator("tbody td", { hasText: "Screened" })).toHaveCount(6, { timeout: 30_000 });
    await page.screenshot({ path: path.join(SCREENS_DIR, "batches.png"), fullPage: true });
    expect((await new AxeBuilder({ page }).disableRules(["color-contrast"]).analyze()).violations).toEqual([]);

    // Open Candidate drawer & inspect every evidence chip type
    await page.getByRole("button", { name: "Inspect" }).first().click();
    await expect(page.getByRole("dialog", { name: "Candidate details drawer" })).toBeVisible();
    await page.screenshot({ path: path.join(SCREENS_DIR, "candidate-drawer.png") });
    expect((await new AxeBuilder({ page }).disableRules(["color-contrast"]).analyze()).violations).toEqual([]);

    const chipChecks = [
      { label: /^code:/, shot: "evidence-code.png" },
      { label: /^commit:/, shot: "evidence-commit.png" },
      { label: /^build:/, shot: "evidence-build.png" },
      { label: /^resume quote$/, shot: "evidence-resume.png" },
      { label: /^View Job Description source$/, shot: "evidence-jd.png" },
    ];
    for (const item of chipChecks) {
      const btn = page.getByRole("button", { name: item.label }).first();
      await btn.click();
      await expect(page.getByRole("dialog", { name: "Evidence viewer drawer" })).toBeVisible();
      await expect(page.locator("table tbody tr").first()).toBeVisible({ timeout: 10_000 });
      await expect(page.getByTestId("evidence-error-chip")).toHaveCount(0);
      await page.screenshot({ path: path.join(SCREENS_DIR, item.shot) });
      await page.getByRole("button", { name: "Close evidence viewer" }).click();
    }
  } finally {
    if (fs.existsSync(zipPath)) fs.unlinkSync(zipPath);
  }
});
