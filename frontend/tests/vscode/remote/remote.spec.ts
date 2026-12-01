import { readFileSync, existsSync } from "node:fs";
import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import {
  MOD,
  openFile,
  openWorkbench,
  rows,
  runCommand,
} from "../connected/support";

const TOKEN = process.env.REMOTE_TOKEN ?? "";
const WORKSPACE = process.env.REMOTE_WORKSPACE ?? "";

test.beforeAll(() => {
  if (!TOKEN || !WORKSPACE)
    throw new Error(
      "set REMOTE_TOKEN and REMOTE_WORKSPACE (REMOTE=1 scripts/vscode_connected_tests.sh does)",
    );
});

/** Everything the browser sends or receives: URLs, headers, bodies of the gateway's replies and every WebSocket frame. */
function recordTraffic(page: Page): string[] {
  const seen: string[] = [];
  const text = (v: string | Buffer) =>
    typeof v === "string" ? v : v.toString("latin1");
  page.on("request", (r) => {
    seen.push(r.url(), JSON.stringify(r.headers()));
    const body = r.postData();
    if (body) seen.push(body);
  });
  page.on("response", async (r) => {
    seen.push(JSON.stringify(r.headers()));
    if (r.url().includes("/remote")) {
      try {
        seen.push(text(await r.body()));
      } catch {
        /* a redirect or an aborted body has none */
      }
    }
  });
  page.on("websocket", (ws) => {
    seen.push(ws.url());
    ws.on("framesent", (f) => seen.push(text(f.payload)));
    ws.on("framereceived", (f) => seen.push(text(f.payload)));
  });
  return seen;
}

test("the workbench opens the container's workspace through the gateway, with no extension-host errors", async ({
  page,
  context,
  baseURL,
}) => {
  const problems: string[] = [];
  page.on("console", (m) => {
    if (m.type() === "error") problems.push(m.text());
  });
  page.on("pageerror", (e) => problems.push(String(e)));
  await openWorkbench(page, context, baseURL!);
  await expect(
    rows(page).filter({ hasText: "README.txt" }).first(),
  ).toBeVisible({ timeout: 30_000 });
  await expect(page.locator(".statusbar")).toContainText("codespy-dev");
  // the read-only snapshot folder is still there next to it
  await expect(page.getByText("Snapshot (read-only)").first()).toBeVisible();
  await page.waitForTimeout(3000);
  expect(
    problems.filter((p) =>
      /Unknown method|ExtHost|terminated unexpectedly|failed to connect/i.test(
        p,
      ),
    ),
  ).toEqual([]);
});

test("a file edited in the workbench is saved inside the container", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  await openFile(page, "README.txt");
  await page.keyboard.press(`${MOD}+End`);
  await page.keyboard.type("\nedited through the gateway");
  await expect
    .poll(() => readFileSync(join(WORKSPACE, "README.txt"), "utf8"), {
      timeout: 20_000,
    })
    .toContain("edited through the gateway");
});

test("a terminal runs a shell in the container's workspace", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  await runCommand(page, "Terminal: Create New Terminal");
  await page.keyboard.press("Enter"); // the folder to start in: Workspace
  const terminal = page.locator(".terminal-wrapper").first();
  await expect(page.locator(".xterm-rows").first()).toContainText(
    "/workspace",
    { timeout: 30_000 },
  );
  await terminal.click();
  const marker = `answer-${Date.now()}.txt`;
  await page.keyboard.type(`echo $((6*7)) > ${marker}`);
  await page.keyboard.press("Enter");
  await expect
    .poll(
      () =>
        existsSync(join(WORKSPACE, marker))
          ? readFileSync(join(WORKSPACE, marker), "utf8").trim()
          : "",
      { timeout: 20_000 },
    )
    .toBe("42");
});

test("the browser never sees the server's connection token", async ({
  page,
  context,
  baseURL,
}) => {
  const traffic = recordTraffic(page);
  await openWorkbench(page, context, baseURL!);
  await expect(
    rows(page).filter({ hasText: "README.txt" }).first(),
  ).toBeVisible({ timeout: 30_000 });
  await page.waitForTimeout(3000);
  const joined = traffic.join("\n");
  expect(joined.includes("/remote/"), "the gateway was used").toBe(true);
  expect(joined.includes(TOKEN)).toBe(false);
  expect(
    await page.evaluate(
      (t) =>
        document.documentElement.outerHTML.includes(t) ||
        JSON.stringify({ ...localStorage }).includes(t) ||
        JSON.stringify({ ...sessionStorage }).includes(t),
      TOKEN,
    ),
  ).toBe(false);
});

test("with the server's extensions loaded, the page still makes no request to another site", async ({
  page,
  context,
  baseURL,
}) => {
  const outside: string[] = [];
  const origin = new URL(baseURL!).origin;
  page.on("request", (r) => {
    const url = r.url();
    if (!url.startsWith(origin) && !/^(data|blob|about):/.test(url))
      outside.push(url);
  });
  await openWorkbench(page, context, baseURL!);
  await expect(
    rows(page).filter({ hasText: "README.txt" }).first(),
  ).toBeVisible({ timeout: 30_000 });
  await page.waitForTimeout(5000);
  expect(outside).toEqual([]);
});
