import { expect, type BrowserContext, type Page } from "@playwright/test";

export const REPOSITORY = process.env.REPOSITORY ?? "";
export const SNAPSHOT = process.env.SNAPSHOT ?? "";
export const MOD = process.platform === "darwin" ? "Meta" : "Control";

export interface Opened {
  sessionId: string;
  csrf: string;
  origin: string;
}

/** A signed-in browser, a fresh agent session on the demo snapshot, and the workbench open on it. */
export async function openWorkbench(
  page: Page,
  context: BrowserContext,
  baseURL: string,
): Promise<Opened> {
  if (!REPOSITORY || !SNAPSHOT)
    throw new Error(
      "set REPOSITORY and SNAPSHOT (scripts/vscode_connected_tests.sh does)",
    );
  const session = await (
    await context.request.get(`${baseURL}/api/v1/session`)
  ).json();
  const created = await context.request.post(
    `${baseURL}/api/v1/agent-sessions`,
    {
      headers: {
        Origin: baseURL,
        "X-CSRF-Token": session.csrf_token,
        "Idempotency-Key": crypto.randomUUID(),
      },
      data: { repository_id: REPOSITORY, snapshot_id: SNAPSHOT, mode: "act" },
    },
  );
  expect(created.status()).toBe(201);
  const agent = await created.json();
  await page.goto(
    `/vscode.html?session=${agent.id}&repo=${REPOSITORY}&snapshot=${SNAPSHOT}`,
  );
  await page.waitForSelector('html[data-workbench="ready"]', {
    timeout: 90_000,
  });
  await page.waitForTimeout(1000);
  return { sessionId: agent.id, csrf: session.csrf_token, origin: baseURL };
}

/** The session's workspace files through the API, as another tab or the agent would change them. */
export function fs(context: BrowserContext, opened: Opened) {
  const base = `${opened.origin}/api/v1/agent-sessions/${opened.sessionId}/fs`;
  const headers = { Origin: opened.origin, "X-CSRF-Token": opened.csrf };
  return {
    async read(path: string): Promise<string> {
      return (
        await context.request.get(`${base}/file`, { params: { path } })
      ).text();
    },
    async etag(path: string): Promise<string> {
      return (
        await context.request.get(`${base}/file`, { params: { path } })
      ).headers()["etag"];
    },
    async write(path: string, text: string, ifMatch?: string) {
      return context.request.put(`${base}/file`, {
        params: { path, create: String(!ifMatch) },
        headers: {
          ...headers,
          "Content-Type": "application/octet-stream",
          ...(ifMatch ? { "If-Match": ifMatch } : {}),
        },
        data: Buffer.from(text),
      });
    },
    async dir(path = "."): Promise<string[]> {
      const body = await (
        await context.request.get(`${base}/dir`, { params: { path } })
      ).json();
      return body.entries.map((e: { name: string }) => e.name);
    },
  };
}

/** Replaces the person's settings file on the server; returns what puts it back. */
export async function setSettings(
  context: BrowserContext,
  baseURL: string,
  content: string,
) {
  const session = await (
    await context.request.get(`${baseURL}/api/v1/session`)
  ).json();
  const headers = { Origin: baseURL, "X-CSRF-Token": session.csrf_token };
  const put = async (text: string) => {
    const current = await (
      await context.request.get(`${baseURL}/api/v1/me/settings`)
    ).json();
    const saved = await context.request.put(`${baseURL}/api/v1/me/settings`, {
      headers,
      data: { content: text, base_revision: current.revision },
    });
    expect(saved.status()).toBe(200);
  };
  await put(content);
  return () => put("{}");
}

export const rows = (page: Page) =>
  page.locator(".explorer-folders-view .monaco-list-row");

export async function openFile(page: Page, name: string) {
  await rows(page)
    .filter({ has: page.getByText(name, { exact: true }) })
    .first()
    .dblclick();
  await page.waitForTimeout(1200);
}

export async function expandFolder(page: Page, name: string) {
  await rows(page)
    .filter({ has: page.getByText(name, { exact: true }) })
    .first()
    .click();
  await page.waitForTimeout(800);
}

export async function runCommand(page: Page, title: string) {
  await page.keyboard.press(`${MOD}+Shift+P`);
  await page.keyboard.type(title);
  await page.waitForTimeout(600);
  await page.keyboard.press("Enter");
  await page.waitForTimeout(800);
}

/** Opens the secondary side bar (the agent) if it is not showing. */
export async function showAgent(page: Page) {
  const composer = page.getByPlaceholder(/Ask the agent/);
  if (!(await composer.isVisible().catch(() => false))) {
    await page.locator('a[aria-label^="Toggle Secondary Side Bar"]').click();
    await composer.waitFor({ timeout: 15_000 });
  }
  return composer;
}

/** The agent's whole demo script: send, review and apply every hunk, allow the test run. */
export async function runAgentScript(
  page: Page,
  prompt = "Fix the token lifetime off by one",
) {
  const composer = await showAgent(page);
  await composer.click();
  await composer.fill(prompt);
  await page.getByRole("button", { name: "Send" }).click();
  await page
    .getByRole("button", { name: "Review changes" })
    .first()
    .waitFor({ timeout: 30_000 });
  await page.getByRole("button", { name: "Review changes" }).first().click();
  await page.getByRole("button", { name: /^Apply \d+ of \d+/ }).click();
  await page
    .getByRole("button", { name: "Allow once" })
    .waitFor({ timeout: 30_000 });
  await page.getByRole("button", { name: "Allow once" }).click();
  await page
    .getByText("All the tests pass")
    .first()
    .waitFor({ timeout: 30_000 });
}
