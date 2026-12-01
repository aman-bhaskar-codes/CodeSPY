import { expect, test, type Page } from "@playwright/test";

/**
 * The session controls against the real API with the local scripted agent: plan mode with plan
 * approval, checkpoints with restore, and the sessions list. See agent-connected.spec.ts for how to run.
 */
const repository = process.env.CODESPY_E2E_REPOSITORY;
const snapshot = process.env.CODESPY_E2E_SNAPSHOT;
const skip =
  !repository || !snapshot || process.env.CODESPY_E2E_AGENT !== "scripted";

const agent = (page: Page) =>
  page.getByRole("complementary", { name: "Agent" });

async function startSession(page: Page, mode: "act" | "plan") {
  await page.goto(`/?repository=${repository}&snapshot=${snapshot}`);
  await agent(page)
    .getByRole("combobox", { name: /^Mode(?!l)/ })
    .selectOption(mode);
  await agent(page)
    .getByRole("button", { name: "Start agent session" })
    .click();
  await expect(page).toHaveURL(/agent=[0-9a-f-]{36}/);
  await expect(
    agent(page).getByRole("status").filter({ hasText: "Ready" }),
  ).toBeVisible();
}

async function send(page: Page, text: string) {
  await agent(page).getByLabel("Message the agent").fill(text);
  await page.keyboard.press("Control+Enter");
}

test("plan mode shows no edit controls until the plan is approved, then the same turn acts", async ({
  page,
}) => {
  test.setTimeout(120_000);
  test.skip(
    skip,
    "Owned real-backend fixture with the local scripted agent required",
  );
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await startSession(page, "plan");
  const mode = agent(page).getByRole("group", { name: "Mode" });
  await expect(mode.getByRole("button", { name: "Plan" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );

  await send(page, "Fix the failing test");
  const approval = agent(page).getByRole("region", { name: "Approval needed" });
  await expect(approval).toContainText("Approve this plan?", {
    timeout: 30_000,
  });
  await expect(
    agent(page).getByRole("article", { name: "Plan", exact: true }),
  ).toContainText("tokens.py");
  await expect(
    agent(page).getByRole("button", {
      name: /Review changes|Allow once|Apply/,
    }),
  ).toHaveCount(0);
  await expect(mode.getByRole("button", { name: "Act" })).toBeDisabled();

  await approval.getByRole("button", { name: "Approve plan" }).click();
  // The server switched the session to act mode and the agent went on to propose the patch.
  await expect(mode.getByRole("button", { name: "Act" })).toHaveAttribute(
    "aria-pressed",
    "true",
    { timeout: 30_000 },
  );
  const patch = agent(page).getByRole("region", { name: "Approval needed" });
  await expect(
    patch.getByRole("button", { name: "Review changes" }),
  ).toBeVisible({ timeout: 30_000 });
  await patch.getByRole("button", { name: "Review changes" }).click();
  await page
    .getByRole("dialog", { name: "Review changes" })
    .getByRole("button", { name: "Apply 3 of 3 hunks" })
    .click();
  await agent(page)
    .getByRole("button", { name: "Deny" })
    .click({ timeout: 30_000 });
  await expect(
    agent(page).getByRole("status").filter({ hasText: "Ready" }),
  ).toBeVisible({ timeout: 30_000 });
  expect(errors).toEqual([]);
});

test("a checkpoint is restored for the conversation and files, and the session list shows both sessions", async ({
  page,
}) => {
  test.setTimeout(150_000);
  test.skip(
    skip,
    "Owned real-backend fixture with the local scripted agent required",
  );
  await startSession(page, "act");
  await send(page, "Fix the failing test again");
  await agent(page)
    .getByRole("button", { name: "Review changes" })
    .first()
    .click({ timeout: 30_000 });
  await page
    .getByRole("dialog", { name: "Review changes" })
    .getByRole("button", { name: "Apply 3 of 3 hunks" })
    .click();
  await agent(page)
    .getByRole("button", { name: "Deny" })
    .click({ timeout: 30_000 });
  await expect(
    agent(page).getByRole("status").filter({ hasText: "Ready" }),
  ).toBeVisible({ timeout: 30_000 });

  const checkpoint = agent(page).getByRole("article", {
    name: /Checkpoint: After applying 3 hunk\(s\)/,
  });
  await expect(checkpoint).toBeVisible();
  await checkpoint.getByRole("button", { name: "Compare" }).click();
  await expect(
    page.getByRole("dialog", { name: "Changes since this checkpoint" }),
  ).toContainText("No files have changed since this checkpoint.");
  await page.keyboard.press("Escape");

  await checkpoint.getByRole("button", { name: "Restore…" }).click();
  const dialog = page.getByRole("dialog", { name: "Restore this checkpoint" });
  await dialog.getByRole("radio", { name: /^Both/ }).check();
  await dialog
    .getByRole("button", { name: "Restore files and conversation" })
    .click();
  await expect(dialog).toBeHidden();
  await expect(checkpoint).toContainText("restored: both", { timeout: 30_000 });
  await expect(
    agent(page).getByRole("status").filter({ hasText: "Ready" }),
  ).toBeVisible();

  // The server also keeps the record: the stored events include the restore.
  const id = new URL(page.url()).searchParams.get("agent");
  const events = await (
    await page.request.get(
      `/api/v1/agent-sessions/${id}/events?after=0&limit=500`,
    )
  ).json();
  expect(events.items.map((e: { type: string }) => e.type)).toContain(
    "checkpoint.restored",
  );
  expect(
    events.items.filter(
      (e: { type: string }) => e.type === "checkpoint.created",
    ),
  ).toHaveLength(1);

  // Back to the list: this session and the earlier ones are there, newest first.
  await agent(page).getByRole("button", { name: "Back to sessions" }).click();
  const list = agent(page).getByRole("list", { name: "Sessions" });
  await expect(list.getByRole("listitem").first()).toContainText(
    "Fix the failing test again",
  );
  expect(await list.getByRole("listitem").count()).toBeGreaterThanOrEqual(2);
  await list
    .getByRole("button", { name: /Open Fix the failing test again/ })
    .first()
    .click();
  await expect(page).toHaveURL(new RegExp(`agent=${id}`));
  await expect(
    agent(page).getByRole("article", { name: /Checkpoint:/ }),
  ).toContainText("restored: both");
});

test("a file is edited and saved, and a stale save is refused with exactly one conflict", async ({
  page,
}) => {
  test.setTimeout(120_000);
  test.skip(
    skip,
    "Owned real-backend fixture with the local scripted agent required",
  );
  const PATH = "backend/app/tokens.py";
  await startSession(page, "act");
  const id = new URL(page.url()).searchParams.get("agent");
  const files = `/api/v1/agent-sessions/${id}/files`;
  const csrf = (await (await page.request.get("/api/v1/session")).json())
    .csrf_token;
  const headers = { "X-CSRF-Token": csrf, Origin: new URL(page.url()).origin };
  const original = await (
    await page.request.get(`${files}?path=${encodeURIComponent(PATH)}`)
  ).json();
  expect(original.content).toContain("base - 1");

  await agent(page).getByRole("button", { name: "Workspace files" }).click();
  const dialog = page.getByRole("dialog", { name: "Workspace files" });
  await dialog.getByLabel(/Open a file by path/).fill(PATH);
  await dialog.getByRole("button", { name: "Open" }).click();
  const editing = page.getByRole("dialog", { name: `Edit ${PATH}` });
  await expect(
    editing.getByRole("region", { name: `Editing ${PATH}` }),
  ).toBeVisible();
  await expect(editing.getByRole("button", { name: "Save" })).toBeDisabled(); // opening changes nothing

  // First save: a plain edit through the editor (wait for Monaco to show the file before typing).
  await expect(page.locator(".monaco-editor .view-lines")).toContainText(
    "Token lifetimes",
  );
  await page.locator(".monaco-editor .view-line").first().click();
  await page.keyboard.press("ControlOrMeta+A");
  await page.keyboard.type("# first edit by the person");
  await expect(editing.getByText("Unsaved changes")).toBeVisible();
  await page.keyboard.press("ControlOrMeta+S");
  await expect(
    editing.getByText(/Saved \(workspace revision \d+\)\./),
  ).toBeVisible();
  const saved = await (
    await page.request.get(`${files}?path=${encodeURIComponent(PATH)}`)
  ).json();
  expect(saved.content).toBe("# first edit by the person");

  // Someone else writes the file with the current hash; the open editor is now stale.
  const other = await page.request.put(files, {
    headers,
    data: {
      path: PATH,
      content: "# written elsewhere",
      base_hash: saved.sha256,
    },
  });
  expect(other.status()).toBe(200);
  await page.locator(".monaco-editor .view-line").first().click();
  await page.keyboard.press("ControlOrMeta+A");
  await page.keyboard.type("# second edit, from a stale base");
  await expect(editing.getByText("Unsaved changes")).toBeVisible();
  await editing.getByRole("button", { name: "Save" }).click();
  const conflict = editing.getByRole("region", {
    name: "Resolve the conflict",
  });
  await expect(conflict).toBeVisible();
  await expect(
    conflict
      .getByRole("heading", { name: "In the workspace now" })
      .locator("xpath=following-sibling::pre"),
  ).toContainText("# written elsewhere");
  expect(
    (
      await (
        await page.request.get(`${files}?path=${encodeURIComponent(PATH)}`)
      ).json()
    ).content,
  ).toBe("# written elsewhere");

  const events = await (
    await page.request.get(
      `/api/v1/agent-sessions/${id}/events?after=0&limit=500`,
    )
  ).json();
  expect(
    events.items.filter(
      (e: { type: string }) => e.type === "workspace.conflict",
    ),
  ).toHaveLength(1);
  expect(
    events.items.filter(
      (e: { type: string }) => e.type === "workspace.revision",
    ),
  ).toHaveLength(2);

  await conflict.getByRole("button", { name: "Keep mine" }).click();
  await expect(
    editing.getByText(/Saved \(workspace revision \d+\)\./),
  ).toBeVisible();
  expect(
    (
      await (
        await page.request.get(`${files}?path=${encodeURIComponent(PATH)}`)
      ).json()
    ).content,
  ).toBe("# second edit, from a stale base");
});
