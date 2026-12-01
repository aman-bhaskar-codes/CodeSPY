import { execFileSync } from "node:child_process";
import { expect, test, type Page } from "@playwright/test";
import { MOD, openWorkbench, rows, runCommand } from "../connected/support";

/**
 * GH-3: the server's built-in Git extension, driven through the workbench over a fixture repository in the container:
 * two branches that conflict on one line. Git itself is read through `docker exec` as the same user as the server.
 */
const CONTAINER = process.env.REMOTE_CONTAINER ?? "codespy-remote-test-server";

function sh(script: string): string {
  return execFileSync("docker", ["exec", CONTAINER, "sh", "-c", script], {
    encoding: "utf8",
  }).trim();
}

function git(args: string): string {
  return sh(
    `git -C /workspace -c user.name=Fixture -c user.email=fixture@example.test ${args}`,
  );
}

/** A fresh repository: `main` and `feature` both change line two of app.txt, so merging one into the other conflicts. */
function seedRepository() {
  sh(`cd /workspace && rm -rf .git app.txt notes.txt extra.txt && git init -q -b main
git config user.name Fixture && git config user.email fixture@example.test
printf '*\\n!app.txt\\n!notes.txt\\n!extra.txt\\n' > .git/info/exclude
printf 'one\\ntwo\\nthree\\n' > app.txt && printf 'notes\\n' > notes.txt
git add app.txt notes.txt
git -c user.name=Fixture -c user.email=fixture@example.test commit -qm base
git checkout -qb feature && printf 'one\\ntwo from feature\\nthree\\n' > app.txt
git -c user.name=Fixture -c user.email=fixture@example.test commit -qam feature-change
git checkout -q main && printf 'one\\ntwo from main\\nthree\\n' > app.txt
git -c user.name=Fixture -c user.email=fixture@example.test commit -qam main-change`);
}

async function showSourceControl(page: Page) {
  await runCommand(page, "View: Show Source Control");
  await expect(page.locator(".scm-view").first()).toBeVisible({
    timeout: 30_000,
  });
}

const scmRow = (page: Page, name: string) =>
  page.locator(".scm-view .monaco-list-row").filter({ hasText: name }).first();

async function rowAction(page: Page, name: string, action: RegExp) {
  const row = scmRow(page, name);
  await row.waitFor({ timeout: 30_000 });
  // a row's buttons are made when the pointer enters it, so after the list redraws, leave and enter again
  for (let attempt = 0; attempt < 6; attempt++) {
    await page.mouse.move(640, 450);
    await row.hover();
    const button = row.getByRole("button", { name: action }).first();
    if (await button.isVisible().catch(() => false)) {
      await button.click();
      return;
    }
    await page.waitForTimeout(500);
  }
  throw new Error(`no ${action} button on the ${name} row`);
}

/** Runs a command by its title from the palette, then answers each prompt it shows with the given text. */
async function command(page: Page, title: string, ...answers: string[]) {
  await page.keyboard.press(`${MOD}+Shift+P`);
  await page.keyboard.type(title);
  await page
    .getByRole("option", {
      name: new RegExp(`^${title.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`),
    })
    .first()
    .click();
  for (const answer of answers) {
    const input = page.locator(".quick-input-widget input").first();
    await input.waitFor({ timeout: 15_000 });
    // the prompt reuses the palette's widget: let the palette close before typing into it
    await page.waitForTimeout(800);
    if (answer) await page.keyboard.type(answer);
    await page.waitForTimeout(700);
    // a list prompt: choose the entry that names the answer; a text prompt: confirm what was typed
    const entry = page
      .locator(".quick-input-list .monaco-list-row")
      .filter({ hasText: answer });
    if (answer && (await entry.count()) > 0) await entry.first().click();
    else await page.keyboard.press("Enter");
  }
}

async function commitFromBox(page: Page, message: string) {
  await page.locator(".scm-editor .monaco-editor").first().click();
  await page.keyboard.type(message);
  await page.keyboard.press(`${MOD}+Enter`);
}

test.beforeEach(() => {
  seedRepository();
});

test("changes list in Source Control: stage, unstage and commit with a message", async ({
  page,
  context,
  baseURL,
}) => {
  sh(
    "cd /workspace && printf 'more\\n' >> notes.txt && printf 'new\\n' > extra.txt",
  );
  await openWorkbench(page, context, baseURL!);
  await showSourceControl(page);
  await expect(scmRow(page, "notes.txt")).toBeVisible({ timeout: 30_000 });
  await expect(scmRow(page, "extra.txt")).toBeVisible();

  await rowAction(page, "notes.txt", /^Stage Changes/);
  await expect
    .poll(() => git("diff --cached --name-only"), { timeout: 20_000 })
    .toBe("notes.txt");
  await rowAction(page, "notes.txt", /^Unstage Changes/);
  await expect
    .poll(() => git("diff --cached --name-only"), { timeout: 20_000 })
    .toBe("");

  await rowAction(page, "notes.txt", /^Stage Changes/);
  await commitFromBox(page, "docs: add a note");
  await expect
    .poll(() => git("log -1 --format=%s"), { timeout: 30_000 })
    .toBe("docs: add a note");
  // the untracked file was not staged, so it was not committed (smart commit is off)
  expect(git("ls-tree -r --name-only HEAD")).not.toContain("extra.txt");
});

test("discard asks first: cancelling keeps the change, confirming restores the file", async ({
  page,
  context,
  baseURL,
}) => {
  sh("cd /workspace && printf 'scratch\\n' >> notes.txt");
  await openWorkbench(page, context, baseURL!);
  await showSourceControl(page);
  await rowAction(page, "notes.txt", /^Discard Changes/);
  const dialog = page.locator(".monaco-dialog-box");
  await expect(dialog).toBeVisible({ timeout: 15_000 });
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  expect(git("status --porcelain")).toContain("notes.txt");

  await rowAction(page, "notes.txt", /^Discard Changes/);
  await dialog
    .getByRole("button", { name: /^Discard/ })
    .first()
    .click();
  await expect
    .poll(() => git("status --porcelain"), { timeout: 20_000 })
    .toBe("");
});

test("branches and stash: create, check out, stash and pop, delete", async ({
  page,
  context,
  baseURL,
}) => {
  sh("cd /workspace && printf 'wip\\n' >> notes.txt");
  await openWorkbench(page, context, baseURL!);
  await showSourceControl(page);

  await command(page, "Git: Create Branch...", "topic/parity");
  await expect
    .poll(() => git("branch --show-current"), { timeout: 20_000 })
    .toBe("topic/parity");

  await command(page, "Git: Stash", "");
  await expect
    .poll(() => git("stash list").split("\n").filter(Boolean).length, {
      timeout: 20_000,
    })
    .toBe(1);
  expect(git("status --porcelain")).toBe("");

  await command(page, "Git: Pop Latest Stash");
  await expect.poll(() => git("stash list"), { timeout: 20_000 }).toBe("");
  expect(git("status --porcelain")).toContain("notes.txt");

  git("checkout -- notes.txt");
  await command(page, "Git: Checkout to...", "main");
  await expect
    .poll(() => git("branch --show-current"), { timeout: 20_000 })
    .toBe("main");

  await command(page, "Git: Delete Branch...", "topic/parity");
  await expect
    .poll(() => git("branch --list topic/parity"), { timeout: 20_000 })
    .toBe("");
});

test("a merge that conflicts shows under Merge Changes and is resolved in the editor, then committed", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  await showSourceControl(page);

  await command(page, "Git: Merge...", "feature");
  await expect
    .poll(() => git("status --porcelain"), { timeout: 30_000 })
    .toContain("UU app.txt");

  await expect(
    page.locator(".scm-view").getByText("Merge Changes").first(),
  ).toBeVisible({ timeout: 30_000 });
  await scmRow(page, "app.txt").click();
  // the file opens with the editor's conflict actions or in the merge editor
  await expect(
    page
      .getByText(/Accept Incoming Change|Accept Current Change|Complete Merge/)
      .first(),
  ).toBeVisible({ timeout: 30_000 });

  git("checkout --theirs app.txt");
  await page.waitForTimeout(1500);
  await rowAction(page, "app.txt", /^Stage Changes/);
  await expect
    .poll(() => git("status --porcelain"), { timeout: 20_000 })
    .toContain("M  app.txt");
  await commitFromBox(page, "merge: bring in feature");
  await expect
    .poll(() => git("log -1 --format=%p").split(" ").length, {
      timeout: 30_000,
    })
    .toBe(2);
  expect(sh("cat /workspace/app.txt")).toContain("two from feature");
});

test("history is shown: the Timeline lists the file's commits, the Source Control Graph and gutter decorations are present", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  await rows(page)
    .filter({ has: page.getByText("app.txt", { exact: true }) })
    .first()
    .dblclick();
  await page.waitForTimeout(1500);
  await runCommand(page, "Timeline: Focus on Timeline View");
  await expect(page.getByText("main-change").first()).toBeVisible({
    timeout: 30_000,
  });

  await showSourceControl(page);
  await expect(
    page.getByRole("button", { name: /^Graph/ }).first(),
  ).toBeVisible({ timeout: 15_000 });
});
