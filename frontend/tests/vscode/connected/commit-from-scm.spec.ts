import { expect, test } from "@playwright/test";
import { fs, openWorkbench, showAgent } from "./support";

test("the agent's changes appear in Source Control and the person commits them", async ({
  page,
  context,
  baseURL,
}) => {
  test.skip(
    process.env.CODESPY_GEMINI_BROWSER_REPAIR !== "1",
    "needs an admission worker and Docker sandbox",
  );
  test.setTimeout(300_000);
  const opened = await openWorkbench(page, context, baseURL!);
  await page.keyboard.press("F1");
  const input = page.locator(".quick-input-widget input");
  await input.fill(">CodeSPY: New Project");
  await page.keyboard.press("Enter");
  await input.fill("Commit Demo");
  await page.keyboard.press("Enter");
  await page.waitForURL(
    (url) => {
      const id = url.searchParams.get("session");
      return id !== null && id !== opened.sessionId;
    },
    { timeout: 65_000 },
  );
  await page.waitForSelector('html[data-workbench="ready"]');
  const sessionId = new URL(page.url()).searchParams.get("session")!;
  const session = await (await context.request.get("/api/v1/session")).json();
  const files = fs(context, {
    sessionId,
    csrf: session.csrf_token,
    origin: baseURL!,
  });

  const composer = await showAgent(page);
  const drives = page.getByRole("switch", { name: "Agent drives" });
  await expect(drives).toBeEnabled({ timeout: 30_000 });
  await drives.click();
  await expect(drives).toBeChecked({ timeout: 10_000 });
  await composer.fill("Build a small task tracker in server.py");
  await page.getByRole("button", { name: "Send" }).click();
  await expect
    .poll(async () => (await files.dir()).sort(), { timeout: 90_000 })
    .toContain("server.py");

  // the person opens Source Control: the server's own Git shows the agent's file
  await page.getByRole("tab", { name: /Source Control/ }).click();
  await expect(
    page.getByRole("treeitem", { name: /server\.py/ }).first(),
  ).toBeVisible({ timeout: 30_000 });
  // and commits it with a message of their own
  const message = page.getByRole("textbox", { name: /Message/ }).first();
  await message.focus();
  await page.keyboard.type("Add the task tracker server");
  await page
    .getByRole("button", { name: /^Commit/ })
    .first()
    .click();
  // with nothing staged the editor offers to stage everything
  await page
    .getByRole("dialog", { name: "Warning" })
    .getByRole("button", { name: "Yes", exact: true })
    .click({ timeout: 20_000 });
  await expect(page.getByRole("treeitem", { name: /server\.py/ })).toHaveCount(
    0,
    { timeout: 30_000 },
  );
  // the script that runs this spec reads the session's repository afterwards
  console.log(`COMMITTED_SESSION=${sessionId}`);
});
