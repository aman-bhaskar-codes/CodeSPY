import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { openWorkbench, runCommand } from "../connected/support";

const CONTAINER = process.env.REMOTE_CONTAINER ?? "codespy-remote-test-server";
const WORKSPACE = process.env.REMOTE_WORKSPACE ?? "";
const read = (name: string) =>
  existsSync(join(WORKSPACE, name))
    ? readFileSync(join(WORKSPACE, name), "utf8").trim()
    : "";

/** Opens a terminal in the workspace folder (the first folder offered) and waits for its prompt. */
async function newTerminal(page: Page) {
  await runCommand(page, "Terminal: Create New Terminal");
  await page.keyboard.press("Enter"); // the folder to start in: Workspace
  await expect(page.locator(".xterm-rows").first()).toContainText(
    "/workspace",
    {
      timeout: 30_000,
    },
  );
  await page.locator(".terminal-wrapper >> visible=true").last().click();
}

async function typeLine(page: Page, text: string) {
  await page.keyboard.type(text);
  await page.keyboard.press("Enter");
}

test("Ctrl+C stops the running command and the shell is back", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  await newTerminal(page);
  await typeLine(page, "sleep 301 && echo finished > ctrlc-finished.txt");
  await page.waitForTimeout(1500);
  expect(
    execFileSync("docker", [
      "exec",
      CONTAINER,
      "sh",
      "-c",
      "grep -l 'sleep.301' /proc/[0-9]*/cmdline 2>/dev/null | wc -l",
    ])
      .toString()
      .trim(),
  ).not.toBe("0"); // it is running
  await page.keyboard.press("Control+C");
  await page.waitForTimeout(800);
  await typeLine(page, "echo alive > ctrlc-alive.txt");
  await expect
    .poll(() => read("ctrlc-alive.txt"), { timeout: 20_000 })
    .toBe("alive");
  expect(read("ctrlc-finished.txt")).toBe(""); // the interrupted command did not finish
});

test("the terminal marks a command that succeeded and one that failed", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  await newTerminal(page);
  await typeLine(page, "true");
  await page.waitForTimeout(1500);
  await typeLine(page, "false");
  await page.waitForTimeout(1500);
  // each finished command leaves a mark; the line waiting for input has an "incomplete" one of its own
  const marks = (kind: string) =>
    page.locator(
      `.terminal-command-decoration.codicon-terminal-decoration-${kind}`,
    );
  await expect(marks("success")).toHaveCount(1, { timeout: 20_000 });
  await expect(marks("error")).toHaveCount(1, { timeout: 20_000 });
});

test("a person's own .bashrc does not break the shell or its command marks", async ({
  page,
  context,
  baseURL,
}) => {
  execFileSync("docker", [
    "exec",
    CONTAINER,
    "sh",
    "-c",
    `printf '%s\\n' "echo bashrc-was-read" "alias ll='ls -la'" "export CS_RC=1" > "$HOME/.bashrc"`,
  ]);
  await openWorkbench(page, context, baseURL!);
  await newTerminal(page);
  await expect(page.locator(".xterm-rows").first()).toContainText(
    "bashrc-was-read",
  );
  await typeLine(page, "echo $CS_RC > rc-env.txt");
  await expect.poll(() => read("rc-env.txt"), { timeout: 20_000 }).toBe("1");
  await typeLine(page, "false");
  await expect(
    page.locator(
      ".terminal-command-decoration.codicon-terminal-decoration-error",
    ),
  ).toHaveCount(1, { timeout: 20_000 });
  execFileSync("docker", [
    "exec",
    CONTAINER,
    "sh",
    "-c",
    'rm -f "$HOME/.bashrc"',
  ]);
});

test("terminals can be split, renamed and killed", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  await newTerminal(page);
  await runCommand(page, "Terminal: Split Terminal");
  const split = page.locator(".terminal-wrapper >> visible=true");
  await expect(split).toHaveCount(2, { timeout: 20_000 });
  await runCommand(page, "Terminal: Rename...");
  await page.keyboard.type("build shell");
  await page.keyboard.press("Enter");
  await expect(
    page.locator(".terminal-tabs-entry, .tabs-list").first(),
  ).toContainText("build shell", {
    timeout: 15_000,
  });
  await runCommand(page, "Terminal: Kill the Active Terminal Instance");
  await expect(split).toHaveCount(1, { timeout: 20_000 });
});

test.fixme("after a page reload the terminal comes back with what it showed", async ({
  page,
  context,
  baseURL,
}) => {
  const opened = await openWorkbench(page, context, baseURL!);
  await newTerminal(page);
  const marker = `history-${Date.now()}`;
  await typeLine(page, `echo ${marker}`);
  await expect(page.locator(".xterm-rows").first()).toContainText(marker);
  await page.reload();
  await page.waitForSelector('html[data-workbench="ready"]', {
    timeout: 90_000,
  });
  // the server keeps the shells across a reload; earlier tests' shells come back too, so look for the one with our line
  await expect
    .poll(
      () => page.locator(".xterm-rows").filter({ hasText: marker }).count(),
      { timeout: 45_000 },
    )
    .toBeGreaterThan(0);
  expect(opened.sessionId).toBeTruthy();
});
