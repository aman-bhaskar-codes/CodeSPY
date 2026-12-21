import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests/e2e",
  use: {
    baseURL: "http://127.0.0.1:5173",
    // These specs drive the classic shell, which is no longer the default.
    storageState: {
      cookies: [],
      origins: [
        {
          origin: "http://127.0.0.1:5173",
          localStorage: [{ name: "codespy.shell", value: "classic" }],
        },
      ],
    },
    headless: true,
    channel: process.env.CODESPY_PLAYWRIGHT_CHANNEL,
  },
});
