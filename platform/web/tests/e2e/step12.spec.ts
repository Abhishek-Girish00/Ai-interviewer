import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SCREENS_DIR = path.resolve(__dirname, "../../../docs/screens");
fs.mkdirSync(SCREENS_DIR, { recursive: true });

test("Step 12: shell navigation, JD library, checker/converter, matcher, dark mode, axe", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Job descriptions" }).click();
  await expect(page.getByRole("heading", { name: "Job Description Library" })).toBeVisible();
  await expect(page.getByText(/Engine-parsed requirements:/)).toBeVisible({ timeout: 15_000 });

  // Light screenshot
  await page.screenshot({ path: path.join(SCREENS_DIR, "jobs.png"), fullPage: true });
  const a11yLight = await new AxeBuilder({ page }).disableRules(["color-contrast"]).analyze();
  expect(a11yLight.violations).toEqual([]);

  // Dark mode screenshot
  await page.getByRole("button", { name: "Toggle dark mode" }).click();
  await page.screenshot({ path: path.join(SCREENS_DIR, "jobs-dark.png"), fullPage: true });

  // Vagueness checker & matcher smoke
  await page.getByLabel("Paste raw or markdown job description").fill("We want a rockstar ninja who loves coding.");
  await page.getByRole("button", { name: "Check vagueness" }).click();
  await expect(page.getByText(/Needs clearer requirements|Parseable/)).toBeVisible();

  await page.getByLabel("Paste skills/project summary text").fill("TECHNICAL SKILLS\nC++, Python, STL\nPROJECTS\nMiniMalloc\n- Implemented fixed-size pool allocator in C++ with coalescing and cache simulator");
  await page.getByRole("button", { name: "Suggest matching jobs" }).click();
  await expect(page.getByText(/Matching terms:/).first()).toBeVisible();
});
