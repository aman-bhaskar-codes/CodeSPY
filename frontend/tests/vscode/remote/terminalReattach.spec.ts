import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { openWorkbench, runCommand } from "../connected/support";

/**
 * Acceptance for the hosted terminal (research brief, "Working terminal"): type a command, see its output, close the tab,
 * come back later and find the same shell. "Same shell" is proved by its process id and a variable only that shell holds,
 * not by what the screen redraws, so the test does not depend on how the buffer is replayed.
 */
const WORKSPACE = process.env.REMOTE_WORKSPACE ?? "";
const read = (name: string) =>
  existsSync(join(WORKSPACE, name))
    ? readFileSync(join(WORKSPACE, name), "utf8").trim()
    : "";
const typeLine = async (page: Page, text: string) => {
  await page.keyboard.type(text);
  await page.keyboard.press("Enter");
};

async function startShell(page: Page, tag: string) {
  await runCommand(page, "Terminal: Kill All Terminals"); // shells left by other tests share this server
  await runCommand(page, "Terminal: Create New Terminal");
  await page.keyboard.press("Enter");
  await expect(page.locator(".xterm-rows").first()).toContainText(
    "/workspace",
    {
      timeout: 30_000,
    },
  );
  await page.locator(".terminal-wrapper >> visible=true").last().click();
  await typeLine(
    page,
    `export CS_ACC=${tag}; echo $$ > ${tag}-before.txt; echo output-${tag}`,
  );
  await expect(page.locator(".xterm-rows").first()).toContainText(
    `output-${tag}`,
    {
      timeout: 20_000,
    },
  );
  await expect
    .poll(() => read(`${tag}-before.txt`), { timeout: 20_000 })
    .not.toBe("");
}

async function comeBack(page: Page, tag: string) {
  await page.waitForSelector('html[data-workbench="ready"]', {
    timeout: 90_000,
  });
  await page.waitForTimeout(4000); // terminals reconnect after the workbench is ready
  await expect(
    page.locator(".terminal-wrapper >> visible=true").first(),
  ).toBeVisible({
    timeout: 45_000,
  });
  await page.locator(".terminal-wrapper >> visible=true").first().click();
  await typeLine(page, `echo "$CS_ACC $$" > ${tag}-after.txt`);
  await expect
    .poll(() => read(`${tag}-after.txt`), { timeout: 30_000 })
    .not.toBe("");
  return read(`${tag}-after.txt`);
}

// KNOWN GAP (docs/acceptance/terminal.md): the shell survives on the server, but a closed tab or a browser reload does not
// reattach it. VS Code keeps processes only for its own "Reload Window" (ShutdownReason.RELOAD).
test.fixme("a tab that is lost without a clean shutdown finds the same shell again", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  const tag = `lost${Date.now()}`;
  await startShell(page, tag);
  const url = page.url();
  await page.close({ runBeforeUnload: false }); // a closed laptop, a dropped network, a killed browser
  const back = await context.newPage();
  await back.goto(url);
  expect(await comeBack(back, tag)).toBe(`${tag} ${read(`${tag}-before.txt`)}`);
});

test.fixme("a browser reload finds the same shell again", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  const tag = `reload${Date.now()}`;
  await startShell(page, tag);
  await page.reload();
  expect(await comeBack(page, tag)).toBe(`${tag} ${read(`${tag}-before.txt`)}`);
});

test("Reload Window keeps the same shell", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  const tag = `winreload${Date.now()}`;
  await startShell(page, tag);
  await runCommand(page, "Developer: Reload Window");
  expect(await comeBack(page, tag)).toBe(`${tag} ${read(`${tag}-before.txt`)}`);
});
