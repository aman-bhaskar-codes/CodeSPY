import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const CODING = "10000000-0000-4000-8000-0000000000c1";
const PLAN = "10000000-0000-4000-8000-0000000000c2";
const REPO = "20000000-0000-4000-8000-000000000001";
const SNAP = "20000000-0000-4000-8000-000000000002";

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

async function start(page: Page, script: "coding" | "plan", id: string) {
  await authorized(page);
  expect(
    (await page.request.post(`/__fake-agent/start/${script}`)).status(),
  ).toBe(202);
  await page.goto(`/?agent=${id}`);
  await expect(
    page.getByRole("complementary", { name: "Agent" }),
  ).toBeVisible();
  await expect(
    page.getByRole("status").filter({ hasText: "Ready" }),
  ).toBeVisible();
}

const agent = (page: Page) =>
  page.getByRole("complementary", { name: "Agent" });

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

test("plan mode shows no edit controls, and approving the plan switches to act", async ({
  page,
}) => {
  await start(page, "plan", PLAN);
  const mode = agent(page).getByRole("group", { name: "Mode" });
  await expect(mode.getByRole("button", { name: "Plan" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(
    agent(page).getByText(/Plan mode: the agent reads and plans/),
  ).toBeVisible();

  await agent(page)
    .getByLabel("Message the agent")
    .fill("fix the failing test");
  await page.keyboard.press("Control+Enter");
  const approval = agent(page).getByRole("region", { name: "Approval needed" });
  await expect(approval).toContainText("Approve this plan?");
  await expect(
    agent(page).getByRole("article", { name: "Plan" }),
  ).toContainText("Change the expiry check");
  await expect(
    agent(page).getByRole("button", {
      name: /Review changes|Apply|Allow once/,
    }),
  ).toHaveCount(0);
  await expect(mode.getByRole("button", { name: "Act" })).toBeDisabled(); // the mode changes between turns only
  await noViolations(page);

  await approval.getByRole("button", { name: "Approve plan" }).click();
  await expect(agent(page)).toContainText("Allowed");
  await expect(mode.getByRole("button", { name: "Act" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(
    agent(page).getByRole("status").filter({ hasText: "Ready" }),
  ).toBeVisible();
  // Back in plan mode by hand, between turns.
  await mode.getByRole("button", { name: "Plan" }).click();
  await expect(mode.getByRole("button", { name: "Plan" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
});

test("a checkpoint can be compared and restored, and the panel says what was restored", async ({
  page,
}) => {
  await start(page, "coding", CODING);
  await agent(page)
    .getByLabel("Message the agent")
    .fill("fix the failing test");
  await page.keyboard.press("Control+Enter");
  await agent(page)
    .getByRole("button", { name: "Review changes" })
    .first()
    .click();
  await page
    .getByRole("dialog", { name: "Review changes" })
    .getByRole("button", { name: "Apply 3 of 3 hunks" })
    .click();
  // Deny the test run: the turn ends, so the session is idle and a restore is allowed.
  await agent(page).getByRole("button", { name: "Deny" }).click();
  await expect(
    agent(page).getByRole("status").filter({ hasText: "Ready" }),
  ).toBeVisible();

  const checkpoint = agent(page).getByRole("article", {
    name: /Checkpoint: After applying 3 hunk\(s\)/,
  });
  await expect(checkpoint).toBeVisible();
  await checkpoint.getByRole("button", { name: "Compare" }).click();
  const compare = page.getByRole("dialog", {
    name: "Changes since this checkpoint",
  });
  await expect(compare).toContainText(
    "No files have changed since this checkpoint.",
  );
  await noViolations(page);
  await page.keyboard.press("Escape");
  await expect(compare).toBeHidden();

  await checkpoint.getByRole("button", { name: "Restore…" }).click();
  const dialog = page.getByRole("dialog", { name: "Restore this checkpoint" });
  await expect(dialog.getByRole("radio", { name: /^Files/ })).toBeChecked();
  await noViolations(page);
  await dialog.getByRole("radio", { name: /^Both/ }).check();
  await dialog
    .getByRole("button", { name: "Restore files and conversation" })
    .click();
  await expect(dialog).toBeHidden();
  await expect(checkpoint).toContainText("restored: both");
  await expect(
    agent(page).getByRole("status").filter({ hasText: "Ready" }),
  ).toBeVisible();
});

test("a restore is refused while the agent works", async ({ page }) => {
  await start(page, "coding", CODING);
  await agent(page)
    .getByLabel("Message the agent")
    .fill("fix the failing test");
  await page.keyboard.press("Control+Enter");
  await agent(page)
    .getByRole("button", { name: "Review changes" })
    .first()
    .click();
  await page
    .getByRole("dialog", { name: "Review changes" })
    .getByRole("button", { name: "Apply 3 of 3 hunks" })
    .click();
  // The agent now waits for the command approval: not idle, so the restore is closed.
  const checkpoint = agent(page).getByRole("article", { name: /Checkpoint:/ });
  await expect(checkpoint).toBeVisible();
  await expect(
    checkpoint.getByRole("button", { name: "Restore…" }),
  ).toBeDisabled();
});

test("sessions are listed, opened and started with a chosen model and mode", async ({
  page,
}) => {
  await authorized(page);
  expect((await page.request.post("/__fake-agent/start/coding")).status()).toBe(
    202,
  );
  let created: Record<string, unknown> | null = null;
  page.on("request", (request) => {
    if (
      request.method() === "POST" &&
      new URL(request.url()).pathname === "/api/v1/agent-sessions"
    )
      created = request.postDataJSON();
  });
  await page.goto(`/?repository=${REPO}&snapshot=${SNAP}`);
  const list = agent(page).getByRole("list", { name: "Sessions" });
  await expect(list.getByRole("listitem")).toHaveCount(1);
  await expect(list).toContainText("New session");
  await noViolations(page);

  await agent(page)
    .getByRole("combobox", { name: /^Model/ })
    .selectOption("deep");
  await agent(page)
    .getByRole("combobox", { name: /^Mode(?!l)/ })
    .selectOption("plan");
  await agent(page)
    .getByRole("button", { name: "Start agent session" })
    .click();
  await expect(page).toHaveURL(/agent=10000000-0000-4000-8000-0000000000c\w/);
  await expect(
    agent(page)
      .getByRole("group", { name: "Mode" })
      .getByRole("button", { name: "Plan" }),
  ).toHaveAttribute("aria-pressed", "true");
  expect(created).toMatchObject({
    repository_id: REPO,
    snapshot_id: SNAP,
    mode: "plan",
    model_profile: "deep",
  });

  await agent(page).getByRole("button", { name: "Back to sessions" }).click();
  await expect(page).not.toHaveURL(/agent=/);
  await expect(list.getByRole("listitem")).toHaveCount(2);
  await list.getByRole("button", { name: /Open/ }).first().click();
  await expect(page).toHaveURL(/agent=/);
});
