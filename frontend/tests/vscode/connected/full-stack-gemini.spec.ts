import { expect, test } from "@playwright/test";
import { fs, openWorkbench, showAgent } from "./support";

test("New Project admits a blank workspace and Gemini builds and previews a full-stack task tracker", async ({
  page,
  context,
  baseURL,
}) => {
  test.skip(
    process.env.CODESPY_FULL_STACK_GEMINI !== "1",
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
  await page
    .getByRole("combobox", { name: "Project stack" })
    .selectOption("full-stack");
  await composer.fill(
    "Build a full-stack task tracker from scratch, in exactly two files. Create server.py with a Python standard-library HTTP backend and SQLite persistence. Create public/index.html with a compact, polished UI using inline CSS only. Do not use Tailwind, CDNs, external fonts, scripts, or links. Include an input labelled Task, button Add task, one list item per task with a checkbox, and a select labelled Filter with All and Open. Use GET /api/tasks for reading and POST /api/tasks for creating. Use a POST /api/ route for updating completion. Keep all data on the server. After both files are approved, start the full-stack preview using the dedicated tool.",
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
  for (let count = 0; count < 2; count++) {
    await expect
      .poll(
        async () => {
          const items = await events();
          const error = items.find((event) => event.type === "error");
          if (error) throw new Error(`Agent error: ${error.payload.code}`);
          return items.filter((event) => event.type === "diff.proposed").length;
        },
        { timeout: 150_000 },
      )
      .toBeGreaterThan(count);
    const review = page.getByRole("button", { name: "Review changes" }).last();
    await review.click({ timeout: 15_000 });
    await page.getByRole("button", { name: /^Apply \d+ of \d+/ }).click();
  }
  const approval = page.getByRole("button", { name: "Allow once" });
  await expect(approval).toBeVisible({ timeout: 150_000 });
  await expect(
    page
      .getByText("Start server.py on port 8001 and frontend on port 3000")
      .first(),
  ).toBeVisible();
  await expect(
    page.locator('iframe[title="Workspace app preview"]'),
  ).toHaveCount(0);
  await approval.click();
  await expect
    .poll(
      async () => {
        const items = await events();
        const launch = items.find(
          (event) =>
            event.type === "tool.call.proposed" &&
            event.payload.tool === "start_full_stack_preview",
        );
        return (
          launch &&
          items.find(
            (event) =>
              event.type === "tool.call.completed" &&
              event.payload.tool_call_id === launch.payload.tool_call_id,
          )?.payload.status
        );
      },
      { timeout: 35_000 },
    )
    .toBe("ok");

  const preview = page.frameLocator('iframe[title="Workspace app preview"]');
  const task = preview.getByRole("textbox", { name: "Task", exact: true });
  await expect(task).toBeVisible({ timeout: 90_000 });
  expect(context.pages()).toEqual([page]);
  const generated = await files.read("public/index.html");
  expect(generated).toContain("/api/tasks");
  expect(generated).not.toMatch(/(?:src|href)\s*=\s*["'](?:https?:)?\/\//i);
  expect(await files.read("server.py")).toContain("sqlite3");
  const items = await events();
  const launch = items.find(
    (event) =>
      event.type === "tool.call.proposed" &&
      event.payload.tool === "start_full_stack_preview",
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
      .filter({ hasText: "Frontend ready on port 3000" })
      .first(),
  ).toBeVisible({ timeout: 20_000 });

  for (const title of ["Completed task", "Open task"]) {
    const created = page.waitForResponse(
      (response) =>
        new URL(response.url()).pathname === "/api/tasks" &&
        response.request().method() === "POST" &&
        response.ok(),
    );
    await task.fill(title);
    await preview
      .getByRole("button", { name: "Add task", exact: true })
      .click();
    await created;
  }
  const completed = preview
    .getByRole("listitem")
    .filter({ hasText: "Completed task" });
  const open = preview.getByRole("listitem").filter({ hasText: "Open task" });
  const saved = page.waitForResponse(
    (response) =>
      new URL(response.url()).pathname.startsWith("/api/") &&
      response.request().method() === "POST" &&
      response.ok(),
  );
  await completed.getByRole("checkbox").check();
  await saved;
  if (process.env.CODESPY_RECORD_DEMO === "1") await page.waitForTimeout(1600);
  const filter = preview.getByLabel("Filter", { exact: true });
  await filter.selectOption({ label: "Open" });
  await expect(completed).toBeHidden();
  await expect(open).toBeVisible();
  if (process.env.CODESPY_RECORD_DEMO === "1") await page.waitForTimeout(1600);
  const reloaded = page.waitForResponse(
    (response) =>
      new URL(response.url()).pathname === "/api/tasks" &&
      response.request().method() === "GET" &&
      response.ok(),
  );
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await reloaded;
  await filter.selectOption({ label: "All" });
  await expect(completed.getByRole("checkbox")).toBeChecked();
  await expect(open).toBeVisible();
  if (process.env.CODESPY_RECORD_DEMO === "1") await page.waitForTimeout(2000);
});
