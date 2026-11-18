import { defineConfig, devices } from "@playwright/test";

process.env.E2E_RUN ||= Date.now().toString(36).slice(-5);

/**
 * Browser end-to-end tests against the running local stack (`make up && make demo`): the
 * dashboard, the API, the agent gateway, the worker, the build daemon and registry, the
 * ACME test CA, and the demo server (vps-1) plus the test server (vps-test) the
 * registration journey sets up over SSH.
 *
 *   pnpm test                 every suite
 *   E2E_HEADED=1 pnpm test    watch it
 *
 * Releases are real: every deploy builds an image and starts a container. The suites share
 * one stack, so they run in a single worker, in file order.
 */
export default defineConfig({
  testDir: "./tests",
  globalSetup: "./global-setup.ts",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 300_000,
  expect: { timeout: 30_000 },
  reporter: [["list"], ["html", { outputFolder: "playwright-report", open: "never" }]],
  outputDir: "test-results",
  use: {
    baseURL: process.env.WEB_URL || "http://localhost:6210",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    headless: !process.env.E2E_HEADED,
    storageState: ".auth/admin.json",
    viewport: { width: 1440, height: 900 },
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } }],
});
