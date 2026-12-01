import { defineConfig } from "@playwright/test";

/** The VSC-0 spike tests against the workbench dev server (`vite.config.vscode.ts`). */
export default defineConfig({
  testDir: "./tests/vscode",
  testMatch: "**/*.spec.ts",
  outputDir: "./test-results-vscode",
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  timeout: 90_000,
  use: {
    baseURL: "http://127.0.0.1:5200",
    headless: true,
    channel: process.env.CODESPY_PLAYWRIGHT_CHANNEL || "chrome",
    viewport: { width: 1280, height: 800 },
    trace: "retain-on-failure",
  },
  webServer: {
    command: "npx vite --config vite.config.vscode.ts",
    url: "http://127.0.0.1:5200/vscode.html",
    reuseExistingServer: true,
    timeout: 120_000,
  },
});
