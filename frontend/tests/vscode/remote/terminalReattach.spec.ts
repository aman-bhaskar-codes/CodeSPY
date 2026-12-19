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

async function terminalCommand(page: Page, command: string) {
  const input = page.locator(".quick-input-widget input:visible");
  if (!(await input.isVisible())) await page.keyboard.press("F1");
  await input.fill(`>Terminal: ${command}`, { timeout: 15_000 });
  await page
    .getByRole("option", { name: new RegExp(`^Terminal: ${command}(,|$)`) })
    .first()
    .click({ timeout: 15_000 });
}

async function startShell(page: Page, tag: string) {
  await terminalCommand(page, "Create New Terminal");
  const workspace = page.getByRole("option", { name: /^Workspace(,|$)/ });
  await expect(workspace).toBeVisible({ timeout: 15_000 });
  await workspace.click();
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
  const recovered = read(`${tag}-after.txt`);
  await typeLine(page, "exit");
  await expect(
    page.locator(".xterm-rows:visible").filter({ hasText: `output-${tag}` }),
  ).toHaveCount(0);
  return recovered;
}

test("a tab that is lost without a clean shutdown finds the same shell again", async ({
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

test("a browser reload finds the same shell again", async ({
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

test("Attach to Session recovers an explicitly detached shell in a new tab", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  const tag = `attach${Date.now()}`;
  await startShell(page, tag);
  const pid = read(`${tag}-before.txt`);
  const url = page.url();
  await terminalCommand(page, "Detach Session");
  await expect(
    page.locator(".xterm-rows:visible").filter({ hasText: `output-${tag}` }),
  ).toHaveCount(0);
  // The remote terminal service saves its new layout with a 500 ms debounce.
  await page.waitForTimeout(700);
  await page.close({ runBeforeUnload: false });
  const back = await context.newPage();
  await back.goto(url);
  await back.waitForSelector('html[data-workbench="ready"]', {
    timeout: 90_000,
  });
  await terminalCommand(back, "Attach to Session");
  await back
    .getByRole("option", { name: new RegExp(`\\b${pid}\\b`) })
    .click({ timeout: 30_000 });
  expect(await comeBack(back, tag)).toBe(`${tag} ${pid}`);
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
