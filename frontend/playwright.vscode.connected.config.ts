import { defineConfig } from "@playwright/test";

/**
 * The workbench against the local API with the scripted demo agent (scripts/agent_local.py), on the origin that API allows.
 * Start the stack with `scripts/vscode_connected_tests.sh`, which also runs this.
 */
export default defineConfig({
  testDir: "./tests/vscode/connected",
  testMatch: "**/*.spec.ts",
  outputDir: "./test-results-vscode-connected",
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  timeout: 120_000,
  use: {
    baseURL: process.env.ORIGIN ?? "http://127.0.0.1:5173",
    headless: true,
    channel: process.env.CODESPY_PLAYWRIGHT_CHANNEL || "chrome",
    viewport: { width: 1280, height: 900 },
    trace: "retain-on-failure",
    video:
      process.env.CODESPY_RECORD_DEMO === "1"
        ? { mode: "on", size: { width: 1280, height: 900 } }
        : "off",
  },
});
