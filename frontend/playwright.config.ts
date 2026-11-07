import { defineConfig } from "@playwright/test";
import path from "node:path";

/**
 * End-to-end journey smoke (issue #5): backend (gate ON with a test-only secret, fresh SQLite
 * file) + production frontend build. Run `npm run build` first, then `npm run test:e2e`.
 */
const backendDir = path.resolve(__dirname, "../backend");
export const E2E_SECRET = "e2e-test-secret"; // test-only value, never a real credential

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: "http://localhost:3000",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    { name: "desktop", use: { browserName: "chromium", viewport: { width: 1280, height: 800 } } },
    {
      name: "mobile",
      use: {
        browserName: "chromium",
        viewport: { width: 375, height: 812 },
        isMobile: true,
        hasTouch: true,
        deviceScaleFactor: 3,
      },
    },
  ],
  webServer: [
    {
      command: "rm -f data/e2e.db && uv run uvicorn app.main:app --port 8000",
      cwd: backendDir,
      url: "http://localhost:8000/api/health",
      reuseExistingServer: false,
      timeout: 120_000,
      env: {
        AWP_ENVIRONMENT: "test",
        AWP_DATABASE_URL: "sqlite:///./data/e2e.db",
        AWP_CORS_ORIGINS: '["http://localhost:3000"]',
        AWP_ACCESS_SECRET: E2E_SECRET,
      },
    },
    {
      command: "npm run start -- --port 3000",
      cwd: __dirname,
      url: "http://localhost:3000",
      reuseExistingServer: false,
      timeout: 120_000,
    },
  ],
});
