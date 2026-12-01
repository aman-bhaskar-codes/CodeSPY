import { expect, test, type Page } from "@playwright/test";

/**
 * The production build, served with the strictest policy it needs, must run without one violation:
 * the shell, the file picker, Monaco (its workers, fonts and styles) and the search panel. The policy
 * below is the one to send from the web server.
 */
export const POLICY = [
  "default-src 'self'",
  "script-src 'self'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data:",
  "font-src 'self' data:",
  "connect-src 'self'",
  "worker-src 'self' blob:",
  "object-src 'none'",
  "base-uri 'none'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

const R = "11111111-1111-4111-8111-111111111111";
const S = "22222222-2222-4222-8222-222222222222";

async function mock(page: Page) {
  await page.route("**/api/v1/**", (route) => {
    const url = new URL(route.request().url());
    const json = (body: unknown) =>
      route.fulfill({
        contentType: "application/json",
        body: JSON.stringify(body),
      });
    if (url.pathname.endsWith("/session"))
      return json({
        principal_id: "fixture-only",
        csrf_token: "fixture-only",
        auth_backend: "local_fixture",
        schema_version: 1,
      });
    if (url.pathname.endsWith("/repositories"))
      return json({
        items: [{ id: R, display_name: "demo", latest_snapshot_id: S }],
        next_cursor: null,
      });
    if (url.pathname.endsWith("/inventory"))
      return json({
        items: [
          {
            id: "f1",
            path: "app/auth.py",
            eligible: true,
            exclusion_reason: null,
            language: "python",
            size_bytes: 1,
            sha256: "a".repeat(64),
          },
        ],
        next_cursor: null,
      });
    if (url.pathname.endsWith("/search/lexical"))
      return json({
        hits: [
          {
            chunk_id: "c1",
            file_id: "f1",
            file_path: "app/auth.py",
            start_line: 2,
            snippet: "def login():",
          },
        ],
        lexical_availability: "available",
        omitted_count: 0,
      });
    if (url.pathname.endsWith("/source-view"))
      return json({
        content_text: "import os\ndef login():\n    return os.getenv('X')\n",
        representation: "model_safe",
        policy_version: "v1",
        content_sha256: "b".repeat(64),
        is_omitted: false,
      });
    return json({ items: [], next_cursor: null });
  });
}

test("the production build runs under a strict policy with no violation", async ({
  page,
}) => {
  const violations: string[] = [];
  await page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", (event) => {
      (window as unknown as { __csp: string[] }).__csp ??= [];
      (window as unknown as { __csp: string[] }).__csp.push(
        `${event.violatedDirective} ${event.blockedURI}`,
      );
    });
  });
  page.on("console", (message) => {
    if (/Content[- ]Security[- ]Policy/i.test(message.text()))
      violations.push(message.text());
  });
  await mock(page);
  // Every document gets the policy as a response header, as the web server would send it.
  await page.route("**/*", async (route) => {
    if (route.request().resourceType() !== "document") return route.fallback();
    const response = await route.fetch();
    await route.fulfill({
      response,
      headers: {
        ...response.headers(),
        "content-security-policy": POLICY,
      },
    });
  });
  await page.goto(`/?repository=${R}&snapshot=${S}`);
  await expect(page.getByRole("tree", { name: "Files" })).toBeVisible();

  await page.getByRole("main").focus();
  await page.keyboard.press("ControlOrMeta+P");
  const box = page.getByRole("combobox", { name: "Go to file" });
  await box.fill("auth");
  await box.press("Enter");
  const source = page.getByRole("region", { name: "Source of app/auth.py" });
  await expect(source).toBeVisible();
  const started = await expect
    .poll(async () => (await source.locator(".monaco-editor").count()) > 0, {
      timeout: 20_000,
    })
    .toBe(true)
    .then(
      () => true,
      () => false,
    );
  if (!started) {
    const seen = await page.evaluate(
      () => (window as unknown as { __csp?: string[] }).__csp ?? [],
    );
    throw new Error(
      `Monaco did not start under the policy: ${JSON.stringify([...violations, ...seen])}`,
    );
  }

  await page.keyboard.press("ControlOrMeta+Shift+F");
  await page.getByRole("searchbox", { name: "Find in files" }).fill("login");
  await page.keyboard.press("Enter");
  await expect(page.getByText("1 match.")).toBeVisible();

  const reported = await page.evaluate(
    () => (window as unknown as { __csp?: string[] }).__csp ?? [],
  );
  expect([...violations, ...reported]).toEqual([]);
});
