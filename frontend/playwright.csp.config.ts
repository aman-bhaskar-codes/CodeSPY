import { defineConfig } from "@playwright/test";

/** The production build under a strict Content-Security-Policy (see tests/csp). */
export default defineConfig({
  testDir: "./tests/csp",
  testMatch: "**/*.spec.ts",
  outputDir: "./test-results-csp",
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: "http://127.0.0.1:4173",
    // These specs drive the classic shell, which is no longer the default.
    storageState: {
      cookies: [],
      origins: [
        {
          origin: "http://127.0.0.1:4173",
          localStorage: [{ name: "codespy.shell", value: "classic" }],
        },
      ],
    },
    headless: true,
    channel: process.env.CODESPY_PLAYWRIGHT_CHANNEL || "chrome",
    trace: "retain-on-failure",
  },
  webServer: {
    command: "npm run build && npx vite preview --port 4173 --strictPort",
    url: "http://127.0.0.1:4173",
    reuseExistingServer: false,
    timeout: 180_000,
  },
});
