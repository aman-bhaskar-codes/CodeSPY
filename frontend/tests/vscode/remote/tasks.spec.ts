import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "@playwright/test";
import { MOD, openWorkbench, runCommand } from "../connected/support";

const WORKSPACE = process.env.REMOTE_WORKSPACE ?? "";

test.beforeAll(() => {
  if (!WORKSPACE)
    throw new Error(
      "set REMOTE_WORKSPACE (REMOTE=1 scripts/vscode_connected_tests.sh does)",
    );
  mkdirSync(join(WORKSPACE, ".vscode"), { recursive: true });
  writeFileSync(
    join(WORKSPACE, ".vscode", "tasks.json"),
    JSON.stringify({
      version: "2.0.0",
      tasks: [
        {
          label: "say hello",
          type: "shell",
          command: "echo hello-from-task > task-output.txt",
          problemMatcher: [],
        },
        // an npm script as a task of the npm type: it is resolved by the server's npm extension, as the detected ones are
        { type: "npm", script: "test", label: "npm: test", problemMatcher: [] },
        {
          label: "lint fixture",
          type: "shell",
          command: "echo 'src/a.ts:3:7: error: bad thing here'; exit 1",
          problemMatcher: {
            owner: "fixture",
            fileLocation: ["relative", "${workspaceFolder}"],
            pattern: {
              regexp: "^(.*):(\\d+):(\\d+):\\s+(error|warning):\\s+(.*)$",
              file: 1,
              line: 2,
              column: 3,
              severity: 4,
              message: 5,
            },
          },
        },
      ],
    }),
  );
  writeFileSync(
    join(WORKSPACE, "package.json"),
    JSON.stringify({
      name: "fixture",
      version: "1.0.0",
      scripts: { test: "echo npm-test-ok > npm-test.txt" },
    }),
  );
});

async function runTask(page: import("@playwright/test").Page, label: string) {
  // "Tasks: Run Task" is not the first fuzzy match for its own name ("Restart Running Task" outranks it), so choose it by name.
  await page.keyboard.press(`${MOD}+Shift+P`);
  await page.keyboard.type("Tasks: Run Task");
  await page
    .getByRole("option", { name: /^Tasks: Run Task(,|$)/ })
    .first()
    .click();
  await page.waitForTimeout(4000); // the task providers (npm, tsc...) answer after the picker opens
  await page.keyboard.type(label);
  await page.waitForTimeout(800);
  await page.keyboard.press("Enter");
  await page.waitForTimeout(1500);
  // a task without a problem matcher of its own asks what to scan its output for: continue without scanning
  if (await page.locator(".quick-input-widget").isVisible()) {
    await page.keyboard.press("Enter");
    await page.waitForTimeout(1000);
  }
}

test("a task from tasks.json runs in the container", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  await runTask(page, "say hello");
  await expect
    .poll(
      () =>
        existsSync(join(WORKSPACE, "task-output.txt"))
          ? readFileSync(join(WORKSPACE, "task-output.txt"), "utf8").trim()
          : "",
      { timeout: 40_000 },
    )
    .toBe("hello-from-task");
});

test("an npm task from tasks.json runs through the server's npm extension", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  await runTask(page, "npm: test");
  await expect
    .poll(
      () =>
        existsSync(join(WORKSPACE, "npm-test.txt"))
          ? readFileSync(join(WORKSPACE, "npm-test.txt"), "utf8").trim()
          : "",
      { timeout: 60_000 },
    )
    .toBe("npm-test-ok");
});

test("a problem matcher turns a task's output into an entry in the Problems view", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  await runTask(page, "lint fixture");
  await runCommand(page, "Problems: Focus on Problems View");
  await expect(page.locator(".part.panel").first()).toContainText(
    "bad thing here",
    { timeout: 40_000 },
  );
  await expect(page.locator(".part.panel").first()).toContainText("a.ts");
});
