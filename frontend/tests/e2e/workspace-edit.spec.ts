import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const CODING = "10000000-0000-4000-8000-0000000000c1";
const PATH = "backend/app/auth.py";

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

const agent = (page: Page) =>
  page.getByRole("complementary", { name: "Agent" });

async function start(page: Page) {
  await authorized(page);
  expect((await page.request.post("/__fake-agent/start/coding")).status()).toBe(
    202,
  );
  await page.goto(`/?agent=${CODING}`);
  await expect(
    agent(page).getByRole("status").filter({ hasText: "Ready" }),
  ).toBeVisible();
}

async function openEditor(page: Page) {
  await agent(page).getByRole("button", { name: "Workspace files" }).click();
  const dialog = page.getByRole("dialog", { name: "Workspace files" });
  await dialog.getByLabel(/Open a file by path/).fill(PATH);
  await dialog.getByRole("button", { name: "Open" }).click();
  const editing = page.getByRole("dialog", { name: `Edit ${PATH}` });
  await expect(
    editing.getByRole("region", { name: `Editing ${PATH}` }),
  ).toBeVisible();
  return editing;
}

/** Replaces the editor's text: Monaco is a canvas of lines, so select everything and insert atomically. */
async function replaceText(page: Page, text: string) {
  await page.locator(".monaco-editor .view-line").first().click(); // focus a line, not the frame
  await page.keyboard.press("ControlOrMeta+A");
  await page.keyboard.press("Backspace");
  await page.keyboard.insertText(text);
}

async function agentEdits(page: Page, content: string) {
  const edited = await page.request.post("/__fake-agent/agent-edit", {
    data: { path: PATH, content },
  });
  expect(edited.status()).toBe(202);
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

const serverText = async (page: Page) =>
  (
    await (
      await page.request.get(
        `/api/v1/agent-sessions/${CODING}/files?path=${encodeURIComponent(PATH)}`,
      )
    ).json()
  ).content as string;

test("a file is opened, edited and saved with Ctrl+S, and the save is on the server", async ({
  page,
}) => {
  await start(page);
  const editing = await openEditor(page);
  await expect(editing.getByRole("button", { name: "Save" })).toBeDisabled(); // opening changes nothing
  await noViolations(page); // the editor with Monaco's editable view
  await replaceText(page, "saved by the person");
  await expect(editing.getByText("Unsaved changes")).toBeVisible();
  await page.keyboard.press("ControlOrMeta+S");
  await expect(
    editing.getByText(/Saved \(workspace revision \d+\)\./),
  ).toBeVisible();
  expect(await serverText(page)).toBe("saved by the person");
  await editing
    .getByRole("button", { name: "Close", exact: true })
    .first()
    .click();
  await expect(
    agent(page).getByRole("button", { name: "Workspace files" }),
  ).toHaveAttribute("title", "Workspace files (1)"); // the badge on the icon counts the changed files
});

test("an agent edit during unsaved typing gives exactly one conflict and no lost text", async ({
  page,
}) => {
  await start(page);
  const editing = await openEditor(page);
  await replaceText(page, "the person's version");
  await agentEdits(page, "the agent's version");
  // The panel noticed: the buffer is left alone and flagged.
  await expect(
    editing.getByText(/The agent changed this file \(revision \d+\)/),
  ).toBeVisible();
  await noViolations(page);

  // Saving anyway is refused by the server and shows the three versions.
  await editing.getByRole("button", { name: "Save" }).click();
  const conflict = editing.getByRole("region", {
    name: "Resolve the conflict",
  });
  await expect(conflict).toContainText("by the agent");
  await expect(
    conflict
      .getByRole("heading", { name: "Yours" })
      .locator("xpath=following-sibling::pre"),
  ).toContainText("the person's version");
  await expect(
    conflict
      .getByRole("heading", { name: "In the workspace now" })
      .locator("xpath=following-sibling::pre"),
  ).toContainText("the agent's version");
  expect(await serverText(page)).toBe("the agent's version"); // nothing was overwritten
  await noViolations(page); // the three-way view

  const events = await (
    await page.request.get(
      `/api/v1/agent-sessions/${CODING}/events?after=0&limit=500`,
    )
  ).json();
  expect(
    events.items.filter(
      (e: { type: string }) => e.type === "workspace.conflict",
    ),
  ).toHaveLength(1);

  await conflict.getByRole("button", { name: "Keep mine" }).click();
  await expect(
    editing.getByText(/Saved \(workspace revision \d+\)\./),
  ).toBeVisible();
  expect(await serverText(page)).toBe("the person's version");
});

test("taking the agent's version drops the unsaved text", async ({ page }) => {
  await start(page);
  const editing = await openEditor(page);
  await replaceText(page, "to be dropped");
  await agentEdits(page, "agent text");
  await editing.getByRole("button", { name: "Compare" }).click();
  await editing.getByRole("button", { name: "Take theirs" }).click();
  await expect(
    editing.getByText("Took the workspace's version."),
  ).toBeVisible();
  await expect(editing.getByRole("button", { name: "Save" })).toBeDisabled();
  expect(await serverText(page)).toBe("agent text");
});

test("a clean buffer follows the agent, and the agent can be asked to rebase", async ({
  page,
}) => {
  await start(page);
  const editing = await openEditor(page);
  await agentEdits(page, "agent wrote this");
  await expect(
    editing.getByText(/Reloaded: the agent changed this file/),
  ).toBeVisible();
  await expect(editing.getByRole("button", { name: "Save" })).toBeDisabled();

  await replaceText(page, "mine, on top of the agent");
  await agentEdits(page, "agent wrote this, again");
  await editing.getByRole("button", { name: "Compare" }).click();
  await editing.getByRole("button", { name: "Ask agent to rebase" }).click();
  await expect(
    editing.getByRole("button", { name: "Asked the agent" }),
  ).toBeDisabled();
  await page.keyboard.press("Escape");
  await expect(
    agent(page).getByRole("article", { name: "You said" }),
  ).toContainText(`I changed ${PATH}`);
});
