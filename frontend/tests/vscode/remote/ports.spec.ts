import { execFileSync } from "node:child_process";
import { expect, test } from "@playwright/test";
import { openWorkbench, runCommand } from "../connected/support";

const CONTAINER = process.env.REMOTE_CONTAINER ?? "codespy-remote-test-server";
const PORT = 3000;

test.beforeAll(() => {
  // A person's dev server inside the container: a static page on its loopback.
  execFileSync("docker", [
    "exec",
    "-d",
    CONTAINER,
    "sh",
    "-c",
    `cd /workspace && echo '<h1>preview ok</h1>' > index.html && exec python3 -m http.server ${PORT} --bind 127.0.0.1`,
  ]);
});

async function previewLink(
  context: import("@playwright/test").BrowserContext,
  baseURL: string,
  sessionId: string,
  port = PORT,
) {
  const session = await (
    await context.request.get(`${baseURL}/api/v1/session`)
  ).json();
  const made = await context.request.post(
    `${baseURL}/api/v1/agent-sessions/${sessionId}/ports/${port}/preview-link`,
    { headers: { Origin: baseURL, "X-CSRF-Token": session.csrf_token } },
  );
  return made;
}

test("the Ports view is there, a port can be forwarded in it, and the server's own list of running ports does not break it", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  await runCommand(page, "Ports: Focus on Ports View");
  const panel = page.locator(".part.panel").first();
  await expect(panel).toContainText("No forwarded ports", { timeout: 30_000 });
  // forward the dev server's port by hand (the view is the person's list of what they want to open)
  await panel.getByText("Forward a Port", { exact: true }).first().click();
  await page.keyboard.type(String(PORT));
  await page.keyboard.press("Enter");
  await expect(panel).toContainText(`/ports/${PORT}/open`, { timeout: 30_000 });
  // the address in the view is stable and holds no credential: the one-time code is made when it is followed
  await expect(panel).not.toContainText("code=");
  await expect(panel).not.toContainText("code%3D");
});

test("following the Ports view's address opens the dev server on the preview origin; another site cannot trigger it", async ({
  page,
  context,
  baseURL,
}) => {
  const opened = await openWorkbench(page, context, baseURL!);
  const open = `${baseURL}/api/v1/agent-sessions/${opened.sessionId}/ports/${PORT}/open`;
  // a request that says it came from another site is refused, and nothing is minted
  const foreign = await context.request.get(open, {
    headers: { "Sec-Fetch-Site": "cross-site" },
    maxRedirects: 0,
  });
  expect(foreign.status()).toBe(403);
  // from this site: a redirect to the preview origin carrying a one-time code, and the landing page
  const same = await context.request.get(`${open}/nested/page?x=1`, {
    headers: { "Sec-Fetch-Site": "same-origin" },
    maxRedirects: 0,
  });
  expect(same.status()).toBe(303);
  const target = new URL(same.headers()["location"]);
  expect(target.hostname.endsWith(".localhost")).toBe(true);
  expect(target.pathname).toBe("/__codespy/enter");
  expect(target.searchParams.get("next")).toBe("/nested/page?x=1");
  // a real navigation shows the page
  const tab = await context.newPage();
  await tab.goto(open);
  await expect(tab.locator("h1")).toHaveText("preview ok");
  expect(new URL(tab.url()).host).not.toBe(new URL(baseURL!).host);
});

test("a preview link opens the dev server once, on its own origin, without the app's cookies", async ({
  page,
  context,
  baseURL,
  browser,
}) => {
  const opened = await openWorkbench(page, context, baseURL!);
  const made = await previewLink(context, baseURL!, opened.sessionId);
  expect(made.status()).toBe(200);
  const { url, expires_in } = await made.json();
  expect(expires_in).toBe(60);
  const link = new URL(url);
  expect(link.host).not.toBe(new URL(baseURL!).host); // another origin
  expect(link.hostname.endsWith(".localhost")).toBe(true);
  expect(link.searchParams.has("code")).toBe(true);

  const appCookies = (await context.cookies()).map((c) => c.name);
  expect(appCookies.length).toBeGreaterThan(0);

  // a browser that holds none of the app's cookies
  const fresh = await browser.newContext();
  const tab = await fresh.newPage();
  const bare = await tab.goto(`${link.origin}/`);
  expect(bare?.status()).toBe(401); // nothing without the link
  await tab.goto(url);
  await expect(tab.locator("h1")).toHaveText("preview ok");
  const previewCookies = await fresh.cookies(link.origin);
  expect(previewCookies.map((c) => c.name)).toEqual(["cs_preview"]);
  expect(previewCookies[0].httpOnly).toBe(true);
  expect(previewCookies[0].sameSite).toBe("Lax");
  for (const name of appCookies)
    expect(previewCookies.map((c) => c.name)).not.toContain(name);
  expect(await tab.evaluate(() => document.cookie)).toBe(""); // HttpOnly: the page cannot read it

  // the link works once: the same link in another browser is refused
  const other = await browser.newContext();
  const second = await other.newPage();
  const replay = await second.goto(url);
  expect(replay?.status()).toBe(403);
  await expect(second.locator("body")).toContainText("no longer works");
  await fresh.close();
  await other.close();
});

test("only the session's owner can ask for a link, and a port with nothing on it says so", async ({
  page,
  context,
  baseURL,
  browser,
}) => {
  const opened = await openWorkbench(page, context, baseURL!);
  // a browser with no sign-in cannot make a link
  const stranger = await browser.newContext();
  const refused = await stranger.request.post(
    `${baseURL}/api/v1/agent-sessions/${opened.sessionId}/ports/${PORT}/preview-link`,
    { headers: { Origin: baseURL! } },
  );
  expect([401, 403, 404]).toContain(refused.status());
  await stranger.close();
  // a port below 1024 is never offered
  expect(
    (await previewLink(context, baseURL!, opened.sessionId, 80)).status(),
  ).toBe(422);

  const made = await previewLink(context, baseURL!, opened.sessionId, 3999);
  const { url } = await made.json();
  const fresh = await browser.newContext();
  const tab = await fresh.newPage();
  const closed = await tab.goto(url);
  expect(closed?.status()).toBe(502);
  await expect(tab.locator("body")).toContainText("port 3999");
  await fresh.close();
});
