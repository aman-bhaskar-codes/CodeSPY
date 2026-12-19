import { expect, test } from "@playwright/test";
import { fs, openWorkbench, showAgent } from "./support";

test("New Project admits a blank workspace and Gemini builds a task tracker and opens its live preview", async ({
  page,
  context,
  baseURL,
}) => {
  test.skip(
    process.env.CODESPY_BUILD_PREVIEW_GEMINI !== "1",
    "needs an admission worker and Docker sandbox",
  );
  test.setTimeout(360_000);
  await context.route("**/*", (route) => {
    const { hostname } = new URL(route.request().url());
    return hostname === "127.0.0.1" || hostname.endsWith(".localhost")
      ? route.continue()
      : route.abort();
  });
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
  await page.getByRole("checkbox", { name: "Build and preview" }).check();
  await composer.fill(
    "Build a working task tracker from scratch. Create just one public/index.html with inline CSS and JavaScript and no dependencies. Include a textbox labelled Task, an Add task button, a completion checkbox for each task, and a select labelled Filter with All and Open options. Open hides completed tasks. Store task text and completion in localStorage and restore them on reload. Put tasks in list items. After the file is approved, use the dedicated preview tool to launch it. Finish with a short report.",
  );
  await page.getByRole("button", { name: "Send" }).click();
  const events = async () => {
    const response = await context.request.get(
      `/api/v1/agent-sessions/${sessionId}/events`,
    );
    expect(response.ok()).toBe(true);
    return (await response.json()).items as Array<{
      type: string;
      payload: {
        tool_call_id?: string;
        code?: string;
        tool?: string;
        status?: string;
        text?: string;
      };
    }>;
  };
  await expect
    .poll(
      async () => {
        const items = await events();
        const error = items.find((event) => event.type === "error");
        if (error) throw new Error(`Agent error: ${error.payload.code}`);
        return items.some((event) => event.type === "approval.requested");
      },
      { timeout: 150_000 },
    )
    .toBe(true);
  const review = page.getByRole("button", { name: "Review changes" }).first();
  await review.click({ timeout: 150_000 });
  await page.getByRole("button", { name: /^Apply \d+ of \d+/ }).click();
  const approval = page.getByRole("button", { name: "Allow once" });
  await expect(approval).toBeVisible({ timeout: 150_000 });
  await expect(
    page
      .getByText("Start Python static server for public/ on 127.0.0.1:3000")
      .first(),
  ).toBeVisible();
  await expect(
    page.locator('iframe[title="Workspace app preview"]'),
  ).toHaveCount(0);
  await approval.click();

  const preview = page.frameLocator('iframe[title="Workspace app preview"]');
  const task = preview.getByRole("textbox", { name: "Task", exact: true });
  await expect(task).toBeVisible({ timeout: 90_000 });
  expect(context.pages()).toEqual([page]);
  const generated = await files.read("public/index.html");
  expect(generated).toContain("localStorage");
  const items = await events();
  const launch = items.find(
    (event) =>
      event.type === "tool.call.proposed" &&
      event.payload.tool === "start_static_preview",
  );
  expect(launch).toBeDefined();
  expect(
    items.some(
      (event) =>
        event.type === "tool.call.completed" &&
        event.payload.tool_call_id === launch!.payload.tool_call_id &&
        event.payload.status === "ok",
    ),
  ).toBe(true);
  await expect(
    page
      .locator(".xterm-rows:visible")
      .filter({ hasText: "Serving public/" })
      .first(),
  ).toBeVisible({ timeout: 20_000 });

  for (const title of ["Completed task", "Open task"]) {
    await task.fill(title);
    await preview
      .getByRole("button", { name: "Add task", exact: true })
      .click();
  }
  const completed = preview
    .getByRole("listitem")
    .filter({ hasText: "Completed task" });
  const open = preview.getByRole("listitem").filter({ hasText: "Open task" });
  await completed.getByRole("checkbox").check();
  if (process.env.CODESPY_RECORD_DEMO === "1") await page.waitForTimeout(1600);
  const filter = preview.getByLabel("Filter", { exact: true });
  await filter.selectOption({ label: "Open" });
  await expect(completed).toBeHidden();
  await expect(open).toBeVisible();
  if (process.env.CODESPY_RECORD_DEMO === "1") await page.waitForTimeout(1600);
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await filter.selectOption({ label: "All" });
  await expect(completed.getByRole("checkbox")).toBeChecked();
  await expect(open).toBeVisible();
  if (process.env.CODESPY_RECORD_DEMO === "1") await page.waitForTimeout(2000);
});
