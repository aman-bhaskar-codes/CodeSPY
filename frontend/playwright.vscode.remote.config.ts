import { defineConfig } from "@playwright/test";

/**
 * The workbench with a dev environment: the local API gives every session a VS Code server in a container, and the workbench
 * opens its workspace through the session gateway. Start the stack with `REMOTE=1 scripts/vscode_connected_tests.sh`.
 */
export default defineConfig({
  testDir: "./tests/vscode/remote",
  testMatch: "**/*.spec.ts",
  outputDir: "./test-results-vscode-remote",
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  timeout: 150_000,
  use: {
    baseURL: process.env.ORIGIN ?? "http://127.0.0.1:5173",
    headless: true,
    channel: process.env.CODESPY_PLAYWRIGHT_CHANNEL || "chrome",
    viewport: { width: 1280, height: 900 },
    trace: "retain-on-failure",
    video: process.env.CODESPY_RECORD_DEMO === "1" ? "on" : "off",
  },
});
