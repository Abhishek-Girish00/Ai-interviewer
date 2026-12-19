import { defineConfig } from "@playwright/test";
import fs from "fs";
import os from "os";
import path from "path";
import { fileURLToPath } from "url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PLATFORM_ROOT = path.resolve(__dirname, "..");
const CHROME_CANDIDATES = [
  path.join(os.homedir(), "Library/Caches/ms-playwright/chromium-1260/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"),
  path.join(os.homedir(), "Library/Caches/ms-playwright/chromium_headless_shell-1260/chrome-headless-shell-mac-arm64/chrome-headless-shell"),
];
const CHROME_BIN = CHROME_CANDIDATES.find((p) => fs.existsSync(p));

export default defineConfig({
  testDir: "./tests/e2e",
  timeout: 120_000,
  retries: 0,
  use: {
    baseURL: "http://127.0.0.1:8012",
    viewport: { width: 1440, height: 900 },
    headless: true,
    launchOptions: CHROME_BIN ? { executablePath: CHROME_BIN } : undefined,
  },
  webServer: {
    command: `AI_INTERVIEWER_DATA_DIR=/tmp/ai_iv_platform_e2e_${Date.now()} ${PLATFORM_ROOT}/.venv/bin/uvicorn api.main:create_app --factory --app-dir ${PLATFORM_ROOT} --host 127.0.0.1 --port 8012 --workers 1`,
    url: "http://127.0.0.1:8012/api/health",
    reuseExistingServer: false,
    timeout: 30_000,
    stdout: "pipe",
    stderr: "pipe",
  },
});
