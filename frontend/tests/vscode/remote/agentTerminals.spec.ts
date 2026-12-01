import { expect, test } from "@playwright/test";
import { openWorkbench, runAgentScript } from "../connected/support";

test("a command the agent runs appears as a read-only terminal named after it, with its output", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  await runAgentScript(page); // the demo agent patches, runs the tests (a command), approves, and runs them again
  // the terminal list shows tabs only with several terminals, so look for the name anywhere in the panel
  const panel = page.locator(".part.panel").first();
  await expect(panel).toContainText(/Agent: /, { timeout: 30_000 });
  // the run's own output, and the outcome line the terminal ends with
  await expect(
    page.locator(".xterm-rows >> visible=true").first(),
  ).toContainText(/passed|failed/, { timeout: 20_000 });
  await expect(
    page.locator(".xterm-rows >> visible=true").first(),
  ).toContainText(/\[(ok|partial|denied|unavailable)/);
  // read-only: typing into it changes nothing
  await page.locator(".terminal-wrapper >> visible=true").last().click();
  await page.keyboard.type("echo should-not-run");
  await page.keyboard.press("Enter");
  await page.waitForTimeout(800);
  await expect(
    page.locator(".xterm-rows >> visible=true").first(),
  ).not.toContainText("should-not-run");
});
