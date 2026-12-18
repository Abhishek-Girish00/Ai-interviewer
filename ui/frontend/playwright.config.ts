import { defineConfig } from "@playwright/test";
import path from "path";
import { fileURLToPath } from "url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const UI_ROOT = path.resolve(__dirname, "..");

export default defineConfig({
  testDir: "./e2e",
  timeout: 120_000,
  retries: 0,
  use: {
    baseURL: "http://127.0.0.1:8011",
    viewport: { width: 1440, height: 900 },
    headless: true,
  },
  webServer: {
    command: `UI_DATA_DIR=/tmp/ai_iv_e2e_data_${Date.now()} ${UI_ROOT}/backend/.venv/bin/uvicorn app.main:app --app-dir ${UI_ROOT}/backend --host 127.0.0.1 --port 8011 --workers 1`,
    url: "http://127.0.0.1:8011/api/health",
    reuseExistingServer: false,
    timeout: 30_000,
  },
});
