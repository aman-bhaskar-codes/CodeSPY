import { expect, test } from "@playwright/test";
import { fs, openWorkbench, showAgent } from "./support";

test("New Project admits a blank workspace and the Gemini builds a persistent task tracker", async ({
  page,
  context,
  baseURL,
}) => {
  test.skip(
    process.env.CODESPY_NEW_PROJECT_GEMINI !== "1",
    "needs an admission worker and Docker sandbox",
  );
  test.setTimeout(360_000);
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

  const smoke =
    "from pathlib import Path; html = Path(\"index.html\").read_text(); assert \"<form\" in html and \"localStorage\" in html and \"<select\" in html; print(\"TASK_TRACKER_TEST_PASS\")";
  const composer = await showAgent(page);
  await composer.fill(
    `Build a working task tracker from scratch. Use create_file to create a self-contained index.html with inline CSS and JavaScript and no dependencies. Include a textbox labelled Task, an Add task button, a completion checkbox for each task, and a select labelled Filter with All and Open options. Open hides completed tasks. Store both task text and completion in localStorage and restore them on page load. Put tasks in list items. After the edit is approved, use run_command exactly once with argv ${JSON.stringify(["python3", "-c", smoke])}. Python is already available. This is the required static smoke test. Run it directly without environment probes, package checks, or browser commands. Finish with a short report.`,
  );
  await page.getByRole("button", { name: "Send" }).click();
  const review = page.getByRole("button", { name: "Review changes" }).first();
  await review.click({ timeout: 150_000 });
  await page.getByRole("button", { name: /^Apply \d+ of \d+/ }).click();
  const approval = page.getByRole("button", { name: "Allow once" });
  await expect(approval).toBeVisible({ timeout: 150_000 });
  const events = async () => {
    const response = await context.request.get(
      `/api/v1/agent-sessions/${sessionId}/events`,
    );
    expect(response.ok()).toBe(true);
    return (await response.json()).items as Array<{
      type: string;
      payload: {
        tool_call_id?: string;
        text?: string;
        summary?: string;
        args_preview?: string;
      };
    }>;
  };
  const proposed = (await events())
    .filter((event) => event.type === "tool.call.proposed")
    .at(-1);
  expect(proposed?.payload.args_preview).toBe(`python3 -c '${smoke}'`);
  await approval.click();
  await expect
    .poll(
      async () => {
        const items = await events();
        const output = items.find(
          (event) =>
            event.type === "tool.call.output" &&
            event.payload.text?.includes("TASK_TRACKER_TEST_PASS"),
        );
        return Boolean(
          output &&
          items.some(
            (event) =>
              event.type === "tool.call.completed" &&
              event.payload.tool_call_id === output.payload.tool_call_id &&
              event.payload.summary?.startsWith("exit code 0 "),
          ),
        );
      },
      { timeout: 90_000 },
    )
    .toBe(true);

  const isolated = await page
    .context()
    .browser()!
    .newContext({ serviceWorkers: "block" });
  try {
    const app = await isolated.newPage();
    const html = await files.read("index.html");
    const appUrl = "http://task-tracker.localhost/generated";
    await isolated.route("**/*", (route) =>
      route.request().url() === appUrl && route.request().isNavigationRequest()
        ? route.fulfill({ contentType: "text/html", body: html })
        : route.abort(),
    );
    await app.goto(appUrl);
    for (const title of ["Completed task", "Open task"]) {
      await app.getByRole("textbox", { name: "Task", exact: true }).fill(title);
      await app.getByRole("button", { name: "Add task", exact: true }).click();
    }
    const completed = app
      .getByRole("listitem")
      .filter({ hasText: "Completed task" });
    await completed.getByRole("checkbox").check();
    const filter = app.getByLabel("Filter", { exact: true });
    await filter.selectOption({ label: "Open" });
    await expect(completed).toBeHidden();
    await expect(
      app.getByRole("listitem").filter({ hasText: "Open task" }),
    ).toBeVisible();
    await app.reload();
    await filter.selectOption({ label: "All" });
    await expect(completed.getByRole("checkbox")).toBeChecked();
    await expect(
      app.getByRole("listitem").filter({ hasText: "Open task" }),
    ).toBeVisible();
  } finally {
    await isolated.close();
  }
});
