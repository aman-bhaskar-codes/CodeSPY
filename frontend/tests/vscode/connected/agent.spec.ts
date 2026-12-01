import { expect, test } from "@playwright/test";
import {
  expandFolder,
  fs,
  openFile,
  openWorkbench,
  runAgentScript,
  runCommand,
} from "./support";

test("the agent's whole script runs in the workbench: patch, hunk review, approval, tests; the fix lands on the server", async ({
  page,
  context,
  baseURL,
}) => {
  const opened = await openWorkbench(page, context, baseURL!);
  await runAgentScript(page);
  expect(await fs(context, opened).read("backend/app/tokens.py")).toContain(
    "ttl = base\n",
  );
  await expect(page.getByText(/\$0\.\d\d of \$5\.00/).first()).toBeVisible();
});

test("Source Control lists the agent's changes and opens a diff against the starting snapshot", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  await runAgentScript(page);
  await runCommand(page, "View: Show Source Control");
  const view = page.locator(".scm-view");
  await expect(view).toContainText("Changes", { timeout: 20_000 });
  await expect(view).toContainText("tokens.py");
  await expect(view).toContainText("auth.py");
  await view.getByText("tokens.py").first().click();
  await expect(page).toHaveTitle(/tokens\.py \(Changes\)/, { timeout: 15_000 });
  const diff = page.locator(".monaco-diff-editor");
  await expect(diff).toContainText("ttl = base - 1"); // the original, from the snapshot
});

test("the Timeline lists the agent's checkpoint for the file, and choosing it offers to restore", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  await runAgentScript(page);
  await runCommand(page, "View: Show Explorer");
  await expandFolder(page, "backend");
  await expandFolder(page, "app");
  await openFile(page, "tokens.py");
  await runCommand(page, "Explorer: Focus on Timeline View");
  await expect(page.getByText("restore point").first()).toBeVisible({
    timeout: 20_000,
  });
  await page.getByText("restore point").first().click();
  await expect(page.locator(".quick-input-widget")).toContainText(
    "Put the workspace files back",
    { timeout: 10_000 },
  );
  await page.keyboard.press("Escape");
});

test("a failing test run appears in the Problems panel, and a later passing run clears it", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  const composer = page.getByPlaceholder(/Ask the agent/);
  await page.locator('a[aria-label^="Toggle Secondary Side Bar"]').click();
  await composer.click();
  await composer.fill("Fix the token lifetime off by one");
  await page.getByRole("button", { name: "Send" }).click();
  await page
    .getByRole("button", { name: "Review changes" })
    .first()
    .waitFor({ timeout: 30_000 });
  await page.getByRole("button", { name: "Review changes" }).first().click();
  await page.getByRole("checkbox", { name: /tokens\.py/ }).focus();
  await page.keyboard.press("Space"); // leave out the tokens.py hunk
  await expect(
    page.getByRole("button", { name: /^Apply 2 of 3/ }),
  ).toBeVisible();
  await page.getByRole("button", { name: /^Apply 2 of 3/ }).click();
  await page
    .getByRole("button", { name: "Allow once" })
    .waitFor({ timeout: 30_000 });
  await page.getByRole("button", { name: "Allow once" }).click();
  await page
    .getByText(/1 failed|1 test failed|failed/)
    .first()
    .waitFor({ timeout: 30_000 });
  // the agent's commands now open terminals, which may already show the panel: focus the Problems view by command, not by toggling
  await runCommand(page, "Problems: Focus on Problems View");
  await expect(page.locator("#workbench\\.parts\\.panel")).toContainText(
    "test_token_lifetime",
    { timeout: 15_000 },
  );

  // the agent proposes the last hunk; applying it and passing the tests clears the problem
  await page.getByRole("button", { name: "Review changes" }).last().click();
  await page.getByRole("button", { name: /^Apply \d+ of \d+/ }).click();
  await page
    .getByRole("button", { name: "Allow once" })
    .waitFor({ timeout: 30_000 });
  await page.getByRole("button", { name: "Allow once" }).click(); // the patch
  await page
    .getByRole("button", { name: "Allow once" })
    .waitFor({ timeout: 30_000 });
  await page.getByRole("button", { name: "Allow once" }).click(); // the test run
  await page
    .getByText(/Fixed\. The checks now include/)
    .first()
    .waitFor({ timeout: 30_000 });
  await expect(page.locator("#workbench\\.parts\\.panel")).not.toContainText(
    "test_token_lifetime",
    { timeout: 15_000 },
  );
});
