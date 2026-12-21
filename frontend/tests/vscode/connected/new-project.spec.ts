import { expect, test } from "@playwright/test";
import { fs, openWorkbench, showAgent } from "./support";

test("New Project admits a blank workspace and the offline agent builds and tests it", async ({
  page,
  context,
  baseURL,
}) => {
  test.skip(
    process.env.CODESPY_NEW_PROJECT_E2E !== "1",
    "needs an admission worker and Docker sandbox",
  );
  test.setTimeout(180_000);
  const opened = await openWorkbench(page, context, baseURL!);
  await page.keyboard.press("F1");
  const input = page.locator(".quick-input-widget input");
  await input.fill(">CodeSPY: New Project");
  await page.keyboard.press("Enter");
  await expect(
    page.getByText("Name your blank project.", { exact: false }),
  ).toBeVisible();
  await input.fill("Task Demo");
  await page.keyboard.press("Enter");
  await page.waitForURL(
    (url) => {
      const id = url.searchParams.get("session");
      return id !== null && id !== opened.sessionId;
    },
    {
      timeout: 65_000,
    },
  );
  await page.waitForSelector('html[data-workbench="ready"]');
  const sessionId = new URL(page.url()).searchParams.get("session")!;
  const session = await (await context.request.get("/api/v1/session")).json();
  const files = fs(context, {
    sessionId,
    csrf: session.csrf_token,
    origin: baseURL!,
  });
  expect(await files.dir()).toEqual(["README.md"]);
  expect(await files.read("README.md")).toContain("# New project");

  const composer = await showAgent(page);
  await composer.fill(
    "Build a task tracker with an add-task form and test it.",
  );
  await page.getByRole("button", { name: "Send" }).click();
  await page.getByRole("button", { name: "Review changes" }).first().click();
  await page.getByRole("button", { name: /^Apply \d+ of \d+/ }).click();
  await page.getByRole("button", { name: "Allow once" }).click();
  await expect(
    page.getByText("Offline build replay finished.").first(),
  ).toBeVisible();
  await expect(
    page.getByText("PASS: app smoke test", { exact: false }).first(),
  ).toBeVisible();

  const app = await context.newPage();
  await app.setContent(await files.read("index.html"));
  await app.getByRole("textbox", { name: "Task" }).fill("Verify delivery");
  await app.getByRole("button", { name: "Add task" }).click();
  await expect(app.getByRole("listitem")).toHaveText("Verify delivery");
});
