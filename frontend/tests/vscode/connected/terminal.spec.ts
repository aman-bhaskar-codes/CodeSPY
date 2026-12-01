import { expect, test } from "@playwright/test";
import { openWorkbench } from "./support";

test("the Terminal view connects to the session's shell: keystrokes come back", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  await page.locator('a[aria-label^="Toggle Panel"]').click();
  await page.getByRole("tab", { name: /Terminal/ }).click();
  await page.locator(".terminal-wrapper, .xterm").first().click();
  await page.keyboard.type("echo hello");
  await expect(
    page
      .locator(
        "#workbench\\.parts\\.panel .xterm-accessibility, #workbench\\.parts\\.panel .xterm-rows",
      )
      .first(),
  ).toContainText("echo hello", { timeout: 15_000 });
  await expect(page.locator("#workbench\\.parts\\.panel")).not.toContainText(
    "connection to the terminal was lost",
  );
});

test("with no session open the terminal says so instead of failing", async ({
  page,
  context,
  baseURL,
}) => {
  await context.request.get(`${baseURL}/api/v1/session`); // signed in, but no agent session chosen
  await page.goto("/vscode.html?shell=vscode");
  await page.waitForSelector('html[data-workbench="ready"]', {
    timeout: 90_000,
  });
  await page.locator('a[aria-label^="Toggle Panel"]').click();
  await page.getByRole("tab", { name: /Terminal/ }).click();
  await expect(page.locator("#workbench\\.parts\\.panel")).toContainText(
    "Open an agent session to use a terminal",
    { timeout: 15_000 },
  );
});
