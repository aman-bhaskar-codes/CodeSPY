import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Locator, type Page } from "@playwright/test";

const SESSION = "10000000-0000-4000-8000-0000000000c1";

/** The workbench's own data is mocked; the agent's routes go to the fixture server's scripted agent. */
async function authorized(page: Page) {
  await page.route("**/api/v1/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/agent-sessions") || path.includes("/agent-sessions/"))
      return route.fallback();
    return route.fulfill({
      contentType: "application/json",
      body: JSON.stringify(
        path.endsWith("/session")
          ? {
              principal_id: "fixture-only",
              csrf_token: "fixture-only",
              auth_backend: "local_fixture",
              schema_version: 1,
            }
          : { items: [], next_cursor: null },
      ),
    });
  });
}

async function open(page: Page) {
  await authorized(page);
  const started = await page.request.post("/__fake-agent/start/coding");
  expect(started.status()).toBe(202);
  await page.goto(`/?agent=${SESSION}`);
  await expect(
    page.getByRole("complementary", { name: "Agent" }),
  ).toBeVisible();
  await expect(
    page.getByRole("status").filter({ hasText: "Ready" }),
  ).toBeVisible();
}

/** Moves focus by Tab alone until the target has it. */
async function tabTo(page: Page, target: Locator, max = 40) {
  for (let i = 0; i < max; i++) {
    if (await target.evaluate((el) => el === document.activeElement)) return;
    await page.keyboard.press("Tab");
  }
  throw new Error("The target was not reached by Tab");
}

/** F6 moves between the parts of the workbench; stops at the agent panel. */
async function focusAgentPanel(page: Page) {
  await page.getByRole("main").focus();
  for (let i = 0; i < 6; i++) {
    await page.keyboard.press("F6");
    if (
      await page
        .locator('[data-part="agent"]')
        .evaluate((el) => el.contains(document.activeElement))
    )
      return;
  }
  throw new Error("F6 never reached the agent panel");
}

async function noViolations(page: Page) {
  const result = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(
    result.violations.map((v) => [
      v.id,
      v.nodes
        .map((n) => `${n.target.join(" ")} :: ${n.any[0]?.message ?? ""}`)
        .slice(0, 3),
    ]),
  ).toEqual([]);
}

const agent = (page: Page) =>
  page.getByRole("complementary", { name: "Agent" });

test("the whole script runs by keyboard alone, with no accessibility violations in any state", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  await open(page);
  await noViolations(page); // the empty panel

  // Reach the message box with F6 and Tab, and send with Ctrl+Enter.
  await focusAgentPanel(page);
  const box = agent(page).getByLabel("Message the agent");
  await tabTo(page, box);
  await page.keyboard.type("fix the failing test");
  await page.keyboard.press("Control+Enter");

  // The agent reads two files and proposes a patch with three hunks.
  const approval = agent(page).getByRole("region", { name: "Approval needed" });
  await expect(approval).toBeVisible();
  await expect(
    agent(page)
      .getByRole("status")
      .filter({ hasText: "Waiting for your approval" }),
  ).toBeVisible();
  await expect(
    agent(page).getByRole("article", { name: "Tool call: read_file" }),
  ).toHaveCount(2);
  await expect(
    agent(page).getByRole("article", { name: "Proposed changes" }),
  ).toContainText("2 files · 3 hunks");
  await noViolations(page); // waiting for approval, with markdown, tool and diff cards

  // Review: leave out the third hunk with Delete, then apply the other two.
  await tabTo(page, approval.getByRole("button", { name: "Review changes" }));
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog", { name: "Review changes" });
  await expect(dialog).toBeVisible();
  await expect(
    dialog.getByRole("region", { name: /Changes in backend\/app\/auth\.py/ }),
  ).toBeVisible();
  await noViolations(page); // the review dialog with Monaco's diff editor
  const tokens = dialog.getByRole("checkbox", { name: /tokens\.py/ });
  await tabTo(page, tokens);
  await expect(
    dialog.getByRole("region", { name: /Changes in backend\/app\/tokens\.py/ }),
  ).toBeVisible();
  await page.keyboard.press("Delete");
  await expect(tokens).not.toBeChecked();
  const apply = dialog.getByRole("button", { name: "Apply 2 of 3 hunks" });
  await tabTo(page, apply);
  await page.keyboard.press("Enter");
  await expect(dialog).toBeHidden();

  // The agent asks to run the tests; "Always allow" lets later runs go ahead.
  const command = agent(page).getByRole("region", { name: "Approval needed" });
  await expect(command.getByText("npm test")).toBeVisible();
  await expect(
    agent(page).getByRole("article", { name: "Proposed changes" }).first(),
  ).toContainText("2 of 3 hunks applied");
  await tabTo(page, command.getByRole("button", { name: "Always allow" }));
  await page.keyboard.press("Enter");

  // One test fails; the output is in the agent log and the failure is on a card.
  await expect(
    agent(page).getByRole("article", { name: "Test result" }).first(),
  ).toContainText("11 passed, 1 failed");
  await page.keyboard.press("Control+Shift+P");
  await page.getByRole("combobox").fill("agent log");
  await page.keyboard.press("Enter");
  const log = page.getByRole("list", { name: "Agent command output" });
  await expect(log).toContainText("FAIL test_token_expiry");
  await expect(page.getByRole("tab", { name: "Agent log" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await noViolations(page); // a failing test, command output in the panel

  // The follow-up patch: review and apply the single hunk. The second test run needs no approval.
  const second = agent(page).getByRole("region", { name: "Approval needed" });
  await expect(
    second.getByRole("button", { name: "Review changes" }),
  ).toBeVisible();
  await tabTo(page, second.getByRole("button", { name: "Review changes" }));
  await page.keyboard.press("Enter");
  const again = page.getByRole("dialog", { name: "Review changes" });
  await tabTo(page, again.getByRole("button", { name: "Apply 1 of 1 hunk" }));
  await page.keyboard.press("Enter");

  // Done: tests pass, two evidence chips, the agent is ready, and the status bar says so.
  await expect(
    agent(page).getByRole("article", { name: "Test result" }).nth(1),
  ).toContainText("12 passed, 0 failed");
  const evidence = agent(page).getByRole("list", {
    name: "Evidence for this answer",
  });
  await expect(evidence.getByRole("listitem")).toHaveCount(2);
  // The verdict is a word and an icon, and a claim shows the source it cites (a button when a snapshot is open).
  await expect(evidence.getByRole("listitem").first()).toContainText(
    "verified",
  );
  await expect(evidence.getByText("backend/app/auth.py:58")).toBeVisible();
  await page.getByRole("tab", { name: "Evidence" }).click();
  await expect(
    page
      .getByRole("region", { name: "Observations" })
      .or(page.getByRole("region", { name: "Inferences" }))
      .first(),
  ).toBeVisible();
  await page.getByRole("tab", { name: "Agent log" }).click();
  await expect(
    agent(page).getByRole("status").filter({ hasText: "Ready" }),
  ).toBeVisible();
  await expect(
    page.getByRole("contentinfo").getByRole("button", { name: "Agent: Ready" }),
  ).toBeVisible();
  await expect(
    agent(page).getByRole("region", { name: "Approval needed" }),
  ).toHaveCount(0);
  await expect(log).toContainText("Tests: 12 passed");
  await noViolations(page);
  expect(errors).toEqual([]);
});

test("a forced disconnect mid-stream resumes without duplicated text", async ({
  page,
}) => {
  await open(page);
  const streams: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/stream")) streams.push(request.url());
  });
  await agent(page)
    .getByLabel("Message the agent")
    .fill("fix the failing test");
  await page.keyboard.press("Control+Enter");
  const first = agent(page)
    .getByRole("article", { name: "Agent said" })
    .first();
  await expect(first).toContainText("I'll");
  const cut = await page.request.post("/__fake-agent/disconnect");
  expect(cut.status()).toBe(202);
  await expect(
    agent(page).getByRole("region", { name: "Approval needed" }),
  ).toBeVisible({ timeout: 15_000 });
  await expect(first).toHaveText(
    "I'll read the failing test and the code it covers.",
  );
  await expect(
    agent(page).getByRole("article", { name: "Tool call: read_file" }),
  ).toHaveCount(2);
  // Every message, tool and card appears once.
  await expect(
    agent(page).getByRole("article", { name: "Agent said" }),
  ).toHaveCount(2);
  await expect(
    agent(page).getByRole("article", { name: "You said" }),
  ).toHaveCount(1);
  const resumed = streams.map((url) =>
    Number(new URL(url).searchParams.get("after")),
  );
  expect(resumed.length).toBeGreaterThanOrEqual(1); // the listener starts after the first connection
  expect(Math.max(...resumed)).toBeGreaterThan(0);
});

test("Escape stops the agent while it works and the box opens again", async ({
  page,
}) => {
  await open(page);
  await agent(page)
    .getByLabel("Message the agent")
    .fill("fix the failing test");
  await page.keyboard.press("Control+Enter");
  await expect(
    agent(page).getByRole("status").filter({ hasText: "Working" }),
  ).toBeVisible();
  await agent(page).getByRole("list", { name: "Agent timeline" }).focus();
  await page.keyboard.press("Escape");
  await expect(
    agent(page).getByRole("status").filter({ hasText: "Stopped" }),
  ).toBeVisible();
  await expect(agent(page).getByLabel("Message the agent")).toBeEnabled();
  await expect(
    agent(page).getByRole("region", { name: "Approval needed" }),
  ).toHaveCount(0);
});

test("Ctrl+Alt+B hides and shows the agent panel and F6 skips it while hidden", async ({
  page,
}) => {
  await open(page);
  await page.getByRole("main").focus();
  await page.keyboard.press("Control+Alt+KeyB");
  await expect(agent(page)).toBeHidden();
  await page.keyboard.press("F6");
  expect(await page.locator('[data-part="agent"]').count()).toBe(0);
  await page.keyboard.press("Control+Alt+KeyB");
  await expect(agent(page)).toBeVisible();
});

const REPO = "20000000-0000-4000-8000-000000000001";
const SNAP = "20000000-0000-4000-8000-000000000002";

test("a session starts from an open snapshot, and applying every hunk uses the approval route", async ({
  page,
}) => {
  await authorized(page);
  const calls: string[] = [];
  page.on("request", (request) => {
    const path = new URL(request.url()).pathname;
    if (request.method() === "POST" && path.includes("/agent-sessions"))
      calls.push(
        path.replace(/[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}/g, "{id}"),
      );
  });
  await page.goto(`/?repository=${REPO}&snapshot=${SNAP}`);
  await expect(
    page.getByRole("button", { name: "Agent: No session" }),
  ).toBeVisible();
  await agent(page)
    .getByRole("button", { name: "Start agent session" })
    .click();
  await expect(page).toHaveURL(/agent=10000000-0000-4000-8000-0000000000c\w/);
  await expect(
    agent(page).getByRole("status").filter({ hasText: "Ready" }),
  ).toBeVisible();

  await agent(page)
    .getByLabel("Message the agent")
    .fill("fix the failing test");
  await page.keyboard.press("Control+Enter");
  const approval = agent(page).getByRole("region", { name: "Approval needed" });
  await approval.getByRole("button", { name: "Review changes" }).click();
  const dialog = page.getByRole("dialog", { name: "Review changes" });
  await dialog.getByRole("button", { name: "Apply 3 of 3 hunks" }).click();
  await expect(dialog).toBeHidden();
  await expect(
    agent(page).getByRole("article", { name: "Proposed changes" }).first(),
  ).toContainText("applied");
  await expect(
    agent(page).getByRole("article", { name: "Proposed changes" }).first(),
  ).not.toContainText("of 3 hunks");
  expect(calls).toContain("/api/v1/agent-sessions");
  expect(calls.some((c) => c.endsWith("/approvals/a1"))).toBe(true);
  expect(calls.some((c) => c.includes("/patches/"))).toBe(false);
});

test("a 429 holds the message box for the time the server asked", async ({
  page,
}) => {
  await open(page);
  await page.route("**/agent-sessions/*/messages", (route) =>
    route.fulfill({
      status: 429,
      headers: { "Retry-After": "2" },
      contentType: "application/json",
      body: JSON.stringify({ code: "rate_limited" }),
    }),
  );
  const box = agent(page).getByLabel("Message the agent");
  await box.fill("hello");
  await page.keyboard.press("Control+Enter");
  await expect(agent(page).getByRole("alert")).toContainText(
    "Try again in 2 seconds",
  );
  await expect(box).toBeDisabled();
  await expect(box).toBeEnabled({ timeout: 6000 });
  await expect(box).toHaveValue("hello");
});

test("a session the server refuses is reported and not retried", async ({
  page,
}) => {
  await authorized(page);
  let streams = 0;
  await page.route("**/agent-sessions/*/events**", (route) =>
    route.fulfill({
      status: 403,
      contentType: "application/json",
      body: JSON.stringify({ code: "forbidden" }),
    }),
  );
  await page.route("**/agent-sessions/*/stream**", (route) => {
    streams += 1;
    return route.fulfill({ status: 403, body: "" });
  });
  await page.goto(`/?agent=${SESSION}`);
  await expect(agent(page).getByRole("alert")).toContainText(
    "do not have access",
  );
  await expect(
    page
      .getByRole("contentinfo")
      .getByRole("button", { name: "Agent: Unavailable" }),
  ).toBeVisible();
  await expect(agent(page).getByLabel("Message the agent")).toBeDisabled();
  expect(streams).toBe(0);
});
