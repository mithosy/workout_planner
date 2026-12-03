import { defineConfig } from "@playwright/test";
import path from "node:path";

/**
 * End-to-end journey smoke (issue #5): backend (a seeded admin account, fresh SQLite file) +
 * production frontend build. Run `npm run build` first, then `npm run test:e2e`.
 */
const backendDir = path.resolve(__dirname, "../backend");
/** The admin the backend seeds from its environment (#72). Test-only values, never real ones. */
export const E2E_ADMIN = { username: "e2e-admin", password: "e2e-admin-password-1" };
// Defaults match the README. Override both to run next to your own dev servers, e.g.
//   NEXT_PUBLIC_API_URL=http://localhost:8001 npm run build
//   E2E_WEB_PORT=3001 E2E_API_PORT=8001 npm run test:e2e
const WEB_PORT = process.env.E2E_WEB_PORT ?? "3000";
const API_PORT = process.env.E2E_API_PORT ?? "8000";

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: `http://localhost:${WEB_PORT}`,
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
      command: `rm -f data/e2e.db && uv run uvicorn app.main:app --port ${API_PORT}`,
      cwd: backendDir,
      url: `http://localhost:${API_PORT}/api/health`,
      reuseExistingServer: false,
      timeout: 120_000,
      env: {
        AWP_ENVIRONMENT: "test",
        AWP_DATABASE_URL: "sqlite:///./data/e2e.db",
        AWP_CORS_ORIGINS: `["http://localhost:${WEB_PORT}"]`,
        AWP_ADMIN_USERNAME: E2E_ADMIN.username,
        AWP_ADMIN_PASSWORD: E2E_ADMIN.password,
        // a developer's backend/.env may hold real recognition keys; the e2e backend must have none
        AWP_ROBOFLOW_API_KEY: "",
        AWP_AI_API_KEY: "",
      },
    },
    {
      command: `npm run start -- --port ${WEB_PORT}`,
      cwd: __dirname,
      url: `http://localhost:${WEB_PORT}`,
      reuseExistingServer: false,
      timeout: 120_000,
    },
  ],
});
