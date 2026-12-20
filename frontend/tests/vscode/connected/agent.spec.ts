import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";
import {
  expandFolder,
  MOD,
  fs,
  openFile,
  openWorkbench,
  runAgentScript,
  runCommand,
  showAgent,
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

test("the Agent view is still there after the workbench is reloaded with the side bar open", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  await showAgent(page);
  await page.reload();
  await page.waitForSelector('html[data-workbench="ready"]', {
    timeout: 90_000,
  });
  await expect(page.getByPlaceholder(/Ask the agent/)).toBeVisible({
    timeout: 15_000,
  });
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

test("the Agent timeline replays the routed catalogue and pending approval after reload", async ({
  page,
  context,
  baseURL,
}) => {
  test.skip(
    process.env.CODESPY_ROUTING_E2E !== "1",
    "needs the connected routing fixture",
  );
  test.setTimeout(180_000);
  const vsix = process.env.CODESPY_ROUTING_VSIX;
  const opened = await openWorkbench(page, context, baseURL!);
  async function send(text: string) {
    const composer = await showAgent(page);
    await expect(
      page.getByRole("status").filter({ hasText: /^Ready$/ }),
    ).toBeVisible();
    await composer.fill(text);
    await page.getByRole("button", { name: "Send" }).click();
  }

  await send("Where is the expiry check defined?");
  const workflows = page.getByRole("region", { name: "Workflow" });
  const evidence = workflows.filter({ hasText: "Evidence lookup" });
  await expect(evidence).toBeVisible();
  const offered = evidence.getByRole("button", { name: /Offered tools/ });
  await offered.focus();
  await page.keyboard.press("Enter");
  await expect(evidence.getByText("read_file", { exact: true })).toBeVisible();
  await expect(evidence.getByText("apply_patch", { exact: true })).toHaveCount(
    0,
  );
  await expect(
    page.getByRole("button", { name: /Open .*auth\.py:/ }).first(),
  ).toBeVisible();
  await expect(
    page.getByText(/The expiry and age checks are in/),
  ).toBeVisible();

  await send("Explain how the expiry checks work");
  await expect(workflows.filter({ hasText: "Reverse engineer" })).toBeVisible();
  await expect(page.getByText(/The expiry and age checks are in/)).toHaveCount(
    2,
  );
  if (vsix) {
    const container = `codespy-dev-${opened.sessionId}`;
    const fixtureMarker = process.env.CODESPY_ROUTING_FIXTURE_MARKER;
    if (!fixtureMarker || !/^[a-zA-Z0-9-]+$/.test(fixtureMarker))
      throw new Error("set the owned routing fixture marker");
    const labels = JSON.parse(
      execFileSync(
        "docker",
        ["inspect", "--format", "{{json .Config.Labels}}", container],
        { encoding: "utf8" },
      ),
    );
    expect(labels["codespy.sandbox.marker"]).toBe(fixtureMarker);
    expect(createHash("sha256").update(readFileSync(vsix)).digest("hex")).toBe(
      "fb730ea4306d09cdc0a3aaa9e9baae28058cc97a4fbfce8b056b377a0639a9fe",
    );
    execFileSync("docker", [
      "exec",
      "-d",
      container,
      "python3",
      "-m",
      "http.server",
      "3000",
      "--bind",
      "127.0.0.1",
    ]);
    execFileSync(
      "docker",
      ["exec", "-i", container, "sh", "-c", "cat > /tmp/codespy-prettier.vsix"],
      { input: readFileSync(vsix), timeout: 30_000 },
    );
    execFileSync(
      "docker",
      [
        "exec",
        container,
        "/opt/vscode-server/bin/code-server-oss",
        "--server-data-dir",
        "/tmp/codespy-routing-server",
        "--install-extension",
        "/tmp/codespy-prettier.vsix",
      ],
      { timeout: 60_000 },
    );
    await send("Check the preview on port 3000");
    await expect(workflows.filter({ hasText: "Preview check" })).toBeVisible();
    const preview = page.getByRole("article", {
      name: "Tool call: inspect_session_preview",
    });
    await expect(preview).toContainText(
      "Inspected initial HTML on preview port 3000.",
    );
    await expect(preview).toContainText("Workspace preview");
  }

  await send("Fix the token lifetime off by one");
  await expect(
    page.getByRole("button", { name: "Review changes" }).first(),
  ).toBeVisible();
  await page.reload();
  await page.waitForSelector('html[data-workbench="ready"]', {
    timeout: 90_000,
  });
  await showAgent(page);
  await expect(workflows).toHaveCount(vsix ? 4 : 3);
  await expect(workflows.filter({ hasText: "Improve" })).toBeVisible();
  await expect(
    page.getByRole("button", { name: /Open .*auth\.py:/ }).first(),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Review changes" }).first(),
  ).toBeVisible();
  expect(await fs(context, opened).read("backend/app/tokens.py")).toContain(
    "ttl = base - 1",
  );
  await page.getByRole("button", { name: "Review changes" }).first().click();
  await page.getByRole("button", { name: /^Apply \d+ of \d+/ }).click();
  const commandApproval = page.getByRole("button", { name: "Allow once" });
  await expect(commandApproval).toBeVisible();
  await commandApproval.click();
  await expect(page.getByText("All the tests pass").first()).toBeVisible();
  expect(await fs(context, opened).read("backend/app/tokens.py")).toContain(
    "ttl = base\n",
  );

  if (vsix) {
    await expect(page.locator(".statusbar")).toContainText("codespy-dev");
    if (!(await page.locator(".explorer-folders-view").isVisible())) {
      await page.getByRole("tab", { name: /^Explorer/ }).click();
    }
    const workspace = page.getByRole("treeitem", {
      name: "Workspace",
      exact: true,
    });
    if ((await workspace.getAttribute("aria-expanded")) !== "true") {
      await workspace.click();
    }
    const file = "routing-format.js";
    await expect(page.getByText(file, { exact: true }).first()).toBeVisible();
    await openFile(page, file);
    await page.keyboard.press("F1");
    await page
      .locator(".quick-input-widget input")
      .fill(">Format Document With");
    await page
      .getByRole("option", {
        name: /^Format Document With/,
      })
      .first()
      .click({ timeout: 15_000 });
    await page
      .getByRole("option", { name: /Prettier/ })
      .first()
      .click({ timeout: 30_000 });
    await page.keyboard.press(`${MOD}+S`);
    await expect
      .poll(() => fs(context, opened).read(file))
      .toBe("const value = { answer: 42, ok: true };\n");
  }
});

test("the Agent Sessions view groups sessions, shows the last reply and says nothing needs the person", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  await runAgentScript(page);
  await page.getByRole("tab", { name: /Agent Sessions/ }).click();
  await expect(
    page.getByRole("status").filter({ hasText: "need" }),
  ).toContainText("Nothing needs you.", { timeout: 20_000 });
  const finished = page.getByRole("region", { name: "finished" });
  await expect(finished).toBeVisible();
  await expect(finished.getByRole("listitem").first()).toContainText(
    /\$\d\.\d\d/,
  );
  await expect(
    finished.getByRole("listitem").first().getByRole("button").first(),
  ).not.toHaveText(/^\s*$/);
});

test("a reverse-engineering answer shows its citations as the server checked them, and a contradicted one is a problem", async ({
  page,
  context,
  baseURL,
}) => {
  test.skip(
    process.env.CODESPY_ROUTING_E2E !== "1",
    "needs the connected routing fixture",
  );
  await openWorkbench(page, context, baseURL!);
  const composer = await showAgent(page);
  await composer.fill("Explain how the expiry checks work");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(
    page
      .getByRole("region", { name: "Workflow" })
      .filter({ hasText: "Reverse engineer" }),
  ).toBeVisible();
  await expect(
    page.getByText(/The expiry and age checks are in/),
  ).toBeVisible();
  // Each answer carries the citations the server checked against the code.
  const cited = page
    .getByRole("list", { name: "Evidence for this answer" })
    .last();
  await expect(cited.getByRole("listitem")).toHaveCount(2);
  await expect(cited).toContainText("is_expired treats a token as expired");
  await expect(cited).toContainText(/verified/i);
  await expect(cited).toContainText("too_old already includes the boundary");
  await expect(cited).toContainText(/contradicted/i);
  // The contradicted one is also reported as a problem, and the verified one is not.
  await expect(page.locator('[id="status.problems"]')).toHaveAttribute(
    "aria-label",
    /Warning/,
    { timeout: 15_000 },
  );
});
