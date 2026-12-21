import { expect, test } from "@playwright/test";
import { fs, openWorkbench, showAgent } from "./support";

test("New Project admits a blank workspace and Gemini tests a full-stack app, repairs a regression, and retests it", async ({
  page,
  context,
  baseURL,
}) => {
  test.skip(
    process.env.CODESPY_GEMINI_BROWSER_REPAIR !== "1",
    "needs an admission worker and Docker sandbox",
  );
  test.setTimeout(540_000);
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
    "Build a small full-stack SQLite task tracker in server.py and public/index.html only. Do not create a plan file. Inline CSS, no external assets. Use an exact Task textbox, Add task button, list items, checkboxes whose aria-label is the exact plain title, and a Filter combobox with All and Open. Use GET /api/tasks and POST /api/tasks with JSON read from self.rfile, plus GET /api/health. Seed a deliberate Open filter bug that shows all tasks. Launch and prove the bug with a browser batch: create a uniquely titled task (Trial alpha), complete it, select Open, and assert that checkbox is hidden. Then diagnose and patch the real defect. For every new browser batch use fresh task names to avoid duplicate labels, never reuse an earlier name. For the passing check, create two new tasks (Trial beta and Control beta), after every Add task click assert its checkbox visible before filling another task, complete only Trial beta, select Open, assert Trial beta is hidden and Control beta is visible. Wait for API-driven UI changes with assertions. The correct Open filter shows only tasks with completed=false. Use the browser tool for testing and file tools for repairs; do not use a shell to seed or mutate task data. Finish only with actual passing evidence.",
  );
  await page.getByRole("button", { name: "Send" }).click();
  const received: Array<{
    seq: number;
    type: string;
    payload: {
      tool_call_id?: string;
      code?: string;
      tool?: string;
      status?: string;
      subject?: { kind: string; ref: string };
      approval_id?: string;
      summary?: string;
      args_preview?: string;
    };
  }> = [];
  const events = async () => {
    const after = received.at(-1)?.seq ?? 0;
    const response = await context.request.get(
      `/api/v1/agent-sessions/${sessionId}/events?after=${after}`,
    );
    expect(response.ok()).toBe(true);
    received.push(...(await response.json()).items);
    return received;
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

  function verifiesFilter(display: string | undefined) {
    if (!display) return false;
    const batch = JSON.parse(display.slice(display.indexOf("["))) as Array<{
      action: string;
      name?: string;
    }>;
    return (
      batch.some(
        (action) =>
          action.action === "assert_hidden" && action.name === "Trial beta",
      ) &&
      batch.some(
        (action) =>
          action.action === "assert_visible" && action.name === "Control beta",
      )
    );
  }
  const allowed = new Set<string>();
  let seen = 0;
  await expect
    .poll(
      async () => {
        const items = await events();
        if (items.length !== seen) {
          seen = items.length;
          const last = items.at(-1)!;
          console.log(
            `event ${last.seq} ${last.type} ${JSON.stringify(last.payload).slice(0, 160)}`,
          );
        }
        const error = items.find((event) => event.type === "error");
        if (error) throw new Error(`Agent error: ${error.payload.code}`);
        const resolved = new Set(
          items
            .filter((event) => event.type === "approval.resolved")
            .map((event) => event.payload.approval_id),
        );
        const pending = items.find(
          (event) =>
            event.type === "approval.requested" &&
            !resolved.has(event.payload.approval_id) &&
            !allowed.has(event.payload.approval_id!),
        );
        const pendingId = pending?.payload.approval_id;
        const subject = pending?.payload.subject;
        if (
          pendingId &&
          subject?.kind === "tool_call" &&
          items.some(
            (e) =>
              e.type === "tool.call.proposed" &&
              e.payload.tool_call_id === subject.ref &&
              e.payload.tool === "run_session_browser_actions",
          )
        ) {
          const actions = page.getByRole("button", { name: "Allow once" });
          if (await actions.isVisible()) {
            await actions.click({ timeout: 5000 });
            allowed.add(pendingId);
          }
        }
        if (pendingId && subject?.kind === "patch") {
          const review = page
            .getByRole("button", { name: "Review changes" })
            .last();
          if (await review.isVisible()) {
            await review.click({ timeout: 5000 });
            await page
              .getByRole("button", { name: /^Apply \d+ of \d+/ })
              .click({ timeout: 5000 });
            allowed.add(pendingId);
            return false;
          }
        }
        const browserCalls = new Map(
          items
            .filter(
              (e) =>
                e.type === "tool.call.proposed" &&
                e.payload.tool === "run_session_browser_actions",
            )
            .map((e) => [e.payload.tool_call_id, e.payload.args_preview]),
        );
        const firstFailure = items.findIndex(
          (e) =>
            e.type === "tool.call.completed" &&
            browserCalls.has(e.payload.tool_call_id) &&
            e.payload.summary?.includes("Browser check failed") &&
            e.payload.status === "invalid",
        );
        const repaired = items.findIndex(
          (e, i) => i > firstFailure && e.type === "workspace.revision",
        );
        return (
          firstFailure >= 0 &&
          repaired > firstFailure &&
          items.some(
            (e, i) =>
              i > repaired &&
              e.type === "tool.call.completed" &&
              browserCalls.has(e.payload.tool_call_id) &&
              e.payload.status === "ok" &&
              verifiesFilter(browserCalls.get(e.payload.tool_call_id)),
          )
        );
      },
      { timeout: 330_000 },
    )
    .toBe(true);
  const after = await events();
  const successfulCalls = new Set(
    after
      .filter(
        (event) =>
          event.type === "tool.call.completed" && event.payload.status === "ok",
      )
      .map((event) => event.payload.tool_call_id),
  );
  const verified = after
    .filter(
      (event) =>
        event.type === "tool.call.proposed" &&
        event.payload.tool === "run_session_browser_actions" &&
        successfulCalls.has(event.payload.tool_call_id) &&
        verifiesFilter(event.payload.args_preview),
    )
    .at(-1)?.payload.args_preview;
  expect(verified).toBeDefined();
  const batch = JSON.parse(verified!.slice(verified!.indexOf("["))) as Array<{
    action: string;
    name?: string;
  }>;
  const title = batch.find((action) => action.action === "assert_hidden")?.name;
  expect(title).toBeTruthy();
  // The pictures kept from the checks open from the panel and show the steps.
  const pictures = page.getByRole("button", {
    name: /^Show \d+ pictures? of this check$/,
  });
  await expect(pictures.first()).toBeVisible();
  await pictures.last().click();
  const figure = page.getByRole("figure", { name: "Browser check pictures" });
  await expect(figure).toBeVisible();
  await expect(figure.getByRole("img").first()).toHaveJSProperty(
    "complete",
    true,
  );
  expect(
    await figure
      .getByRole("img")
      .first()
      .evaluate((img: HTMLImageElement) => img.naturalWidth),
  ).toBeGreaterThan(100);
  const refresh = page.getByRole("button", { name: "Refresh", exact: true });
  if (!(await refresh.isVisible())) {
    await page
      .getByRole("button", { name: "More actions", exact: true })
      .click({ timeout: 10000 });
    await page
      .getByRole("button", { name: "Live preview", exact: true })
      .click({ timeout: 10000 });
    const prompt = page.locator(".quick-input-widget input:visible");
    await prompt.fill("3000", { timeout: 10000 });
    await prompt.press("Enter");
  }
  await refresh.click({ timeout: 15000 });
  const completed = preview
    .getByRole("listitem")
    .filter({ hasText: title })
    .locator("input:checked");
  await expect(completed.first()).toBeVisible();
  await preview
    .getByRole("combobox", { name: "Filter", exact: true })
    .selectOption({ label: "Open" });
  await expect(completed.first()).toBeHidden();
  await expect(
    preview.getByRole("checkbox", { name: "Control beta", exact: true }),
  ).toBeVisible();
  if (process.env.CODESPY_DEMO_CITES === "1") {
    // The recorded turns trace the filter before patching: both findings are checked against the page.
    const cited = page
      .getByRole("list", { name: "Evidence for this answer" })
      .last();
    await expect(cited.getByRole("listitem")).toHaveCount(2);
    await expect(cited).toContainText("lowercase string open");
    await expect(cited).toContainText("capitalised string Open");
    await expect(cited).not.toContainText(/contradicted/i);
  }
  // The failed first browser check was repeated after the patch and passed: it is no longer a problem.
  const problems = page.locator('[id="status.problems"]');
  console.log(
    `status bar problems: ${await problems.getAttribute("aria-label").catch(() => "(none)")}`,
  );
  await expect(problems).toHaveAttribute("aria-label", /No Problems/, {
    timeout: 15_000,
  });
  if (process.env.CODESPY_RECORD_DEMO === "1") await page.waitForTimeout(2500);
});
