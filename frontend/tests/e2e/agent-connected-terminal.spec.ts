import { expect, test, type Page } from "@playwright/test";

/**
 * The terminal against the real API with the local runtime (an echo shell in the fake sandbox):
 * proxy, login cookie and origin check, keys in, output out, exit status. See agent-connected.spec.ts
 * for how to run.
 */
const repository = process.env.CODESPY_E2E_REPOSITORY;
const snapshot = process.env.CODESPY_E2E_SNAPSHOT;
const skip =
  !repository || !snapshot || process.env.CODESPY_E2E_AGENT !== "scripted";

const agent = (page: Page) =>
  page.getByRole("complementary", { name: "Agent" });

test("a terminal opens in the session's sandbox, echoes keys and reports its exit status", async ({
  page,
}) => {
  test.setTimeout(90_000);
  test.skip(skip, "Owned real-backend fixture with the local runtime required");
  await page.goto(`/?repository=${repository}&snapshot=${snapshot}`);
  await agent(page)
    .getByRole("button", { name: "Start agent session" })
    .click();
  await expect(page).toHaveURL(/agent=[0-9a-f-]{36}/);
  await expect(
    agent(page).getByRole("status").filter({ hasText: "Ready" }),
  ).toBeVisible();

  await page.getByRole("main").focus();
  await page.keyboard.press("Control+Backquote");
  await page.getByRole("button", { name: "New terminal" }).click();
  await expect(
    page.getByRole("region", { name: "Terminal 1", exact: true }),
  ).toBeVisible();
  await page.locator(".xterm-helper-textarea").focus();
  await page.keyboard.type("hello from the browser");
  await expect(page.locator(".xterm-accessibility")).toContainText(
    "hello from the browser",
    { timeout: 20_000 },
  );
  await page.keyboard.press("Enter");
  await page.keyboard.type("exit 5");
  await page.keyboard.press("Enter");
  await expect(page.getByText("Ended with exit status 5.")).toBeVisible({
    timeout: 20_000,
  });
});
