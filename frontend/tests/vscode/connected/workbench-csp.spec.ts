import { expect, test } from "@playwright/test";
import { MOD, openWorkbench, showAgent } from "./support";

/**
 * The production workbench build under the policy the web server sends. Dev servers inject inline scripts, so this
 * only runs against `PRODUCTION=1 scripts/vscode_connected_tests.sh`.
 */
export const WORKBENCH_POLICY = [
  "default-src 'self'",
  "script-src 'self'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  "connect-src 'self'",
  "worker-src 'self' blob:",
  "object-src 'none'",
  "base-uri 'none'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

test("the production workbench runs under the strict policy with no violation", async ({
  page,
  context,
  baseURL,
}) => {
  test.skip(process.env.PRODUCTION !== "1", "needs the production build");
  const seen: string[] = [];
  await page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", (event) => {
      (window as unknown as { __csp: string[] }).__csp ??= [];
      (window as unknown as { __csp: string[] }).__csp.push(
        `${event.violatedDirective} ${event.blockedURI} ${event.sourceFile ?? ""}`,
      );
    });
  });
  page.on("console", (message) => {
    if (/Content[- ]Security[- ]Policy/i.test(message.text()))
      seen.push(message.text().slice(0, 300));
  });
  const header =
    process.env.CODESPY_CSP_MODE === "report-only"
      ? "content-security-policy-report-only"
      : "content-security-policy";
  await page.route("**/*", async (route) => {
    if (route.request().resourceType() !== "document") return route.fallback();
    const response = await route.fetch();
    await route.fulfill({
      response,
      headers: { ...response.headers(), [header]: WORKBENCH_POLICY },
    });
  });

  await openWorkbench(page, context, baseURL!);
  await showAgent(page);
  // The editor, its workers and the terminal are the parts that need relaxed directives.
  await page.keyboard.press(`${MOD}+P`);
  await page.keyboard.type("auth");
  await page.keyboard.press("Enter");
  await page.waitForTimeout(3000);
  await page.keyboard.press("Control+`");
  await page.waitForTimeout(3000);

  const reported = await page.evaluate(
    () => (window as unknown as { __csp?: string[] }).__csp ?? [],
  );
  expect([...new Set([...seen, ...reported])]).toEqual([]);
});
