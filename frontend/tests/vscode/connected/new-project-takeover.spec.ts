import { expect, test } from "@playwright/test";
import { fs, openWorkbench, showAgent } from "./support";

test("a New Project with Agent drives on: the agent writes the app and nothing asks for approval", async ({
  page,
  context,
  baseURL,
}) => {
  test.skip(
    process.env.CODESPY_GEMINI_BROWSER_REPAIR !== "1",
    "needs an admission worker and Docker sandbox",
  );
  test.setTimeout(240_000);
  const opened = await openWorkbench(page, context, baseURL!);
  await page.keyboard.press("F1");
  const input = page.locator(".quick-input-widget input");
  await input.fill(">CodeSPY: New Project");
  await page.keyboard.press("Enter");
  await input.fill("Drive Demo");
  await page.keyboard.press("Enter");
  await page.waitForURL(
    (url) => {
      const id = url.searchParams.get("session");
      return id !== null && id !== opened.sessionId;
    },
    { timeout: 65_000 },
  );
  await page.waitForSelector('html[data-workbench="ready"]');
  const sessionId = new URL(page.url()).searchParams.get("session")!;
  const session = await (await context.request.get("/api/v1/session")).json();
  const files = fs(context, {
    sessionId,
    csrf: session.csrf_token,
    origin: baseURL!,
  });

  const composer = await showAgent(page);
  const drives = page.getByRole("switch", { name: "Agent drives" });
  await expect(drives).toBeEnabled({ timeout: 30_000 });
  await drives.click();
  await expect(drives).toBeChecked({ timeout: 10_000 });
  await composer.fill(
    "Build a small task tracker in server.py and public/index.html",
  );
  await page.getByRole("button", { name: "Send" }).click();

  await expect
    .poll(async () => (await files.dir()).sort(), { timeout: 90_000 })
    .toEqual(expect.arrayContaining(["server.py", "public"]));
  expect(await files.read("server.py")).toContain("ThreadingHTTPServer");
  // let the rest of the turn run (the done-gate sends the model back; the replay continues)
  await expect(
    page
      .getByText("Tool call: apply_patch")
      .or(page.getByRole("article", { name: "Tool call: apply_patch" })),
  ).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("button", { name: "Allow once" })).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: /^Apply \d+ of \d+/ }),
  ).toHaveCount(0);
});
