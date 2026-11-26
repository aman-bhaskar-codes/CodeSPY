import { expect, test } from "@playwright/test";

/**
 * The agent panel against the real API, with the local scripted agent (`CODESPY_AGENT_LOCAL=scripted`
 * on scripts/phase2_local.py). The same story the fixture test walks: two of three hunks, a failing run,
 * the last hunk, a passing run.
 */
test("the scripted agent session runs through the panel against the real API", async ({
  page,
}) => {
  test.setTimeout(120_000);
  const repository = process.env.CODESPY_E2E_REPOSITORY;
  const snapshot = process.env.CODESPY_E2E_SNAPSHOT;
  test.skip(
    !repository || !snapshot || process.env.CODESPY_E2E_AGENT !== "scripted",
    "Owned real-backend fixture with the local scripted agent required",
  );
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const posts: string[] = [];
  page.on("request", (request) => {
    const path = new URL(request.url()).pathname;
    if (request.method() === "POST" && path.includes("/agent-sessions"))
      posts.push(path);
  });

  await page.goto(`/?repository=${repository}&snapshot=${snapshot}`);
  const agent = page.getByRole("complementary", { name: "Agent" });
  await agent.getByRole("button", { name: "Start agent session" }).click();
  await expect(page).toHaveURL(/agent=[0-9a-f-]{36}/);
  await expect(
    agent.getByRole("status").filter({ hasText: "Ready" }),
  ).toBeVisible();

  await agent.getByLabel("Message the agent").fill("Fix the failing test");
  await page.keyboard.press("Control+Enter");

  // A patch of three hunks in two files; leave out the third and apply the other two.
  const approval = agent.getByRole("region", { name: "Approval needed" });
  await expect(approval).toBeVisible({ timeout: 30_000 });
  await approval.getByRole("button", { name: "Review changes" }).click();
  const dialog = page.getByRole("dialog", { name: "Review changes" });
  await dialog.getByRole("checkbox", { name: /tokens\.py/ }).uncheck();
  await dialog.getByRole("button", { name: "Apply 2 of 3 hunks" }).click();
  await expect(dialog).toBeHidden();
  await expect(
    agent.getByRole("article", { name: "Proposed changes" }).first(),
  ).toContainText("2 of 3 hunks applied");

  // The tests run after approval and one fails, because the left-out hunk is the fix for it.
  const command = agent.getByRole("region", { name: "Approval needed" });
  await expect(command.getByRole("button", { name: "Allow once" })).toBeVisible(
    { timeout: 30_000 },
  );
  await command.getByRole("button", { name: "Allow once" }).click();
  await expect(
    agent.getByRole("article", { name: "Test result" }).first(),
  ).toContainText("2 passed, 1 failed", {
    timeout: 30_000,
  });

  // The agent proposes the last hunk; applying all of it uses the approval route.
  const second = agent.getByRole("region", { name: "Approval needed" });
  await expect(
    second.getByRole("button", { name: "Review changes" }),
  ).toBeVisible({ timeout: 30_000 });
  await second.getByRole("button", { name: "Review changes" }).click();
  await page
    .getByRole("dialog", { name: "Review changes" })
    .getByRole("button", { name: "Apply 1 of 1 hunk" })
    .click();
  const again = agent.getByRole("region", { name: "Approval needed" });
  await expect(again.getByRole("button", { name: "Allow once" })).toBeVisible({
    timeout: 30_000,
  });
  await again.getByRole("button", { name: "Allow once" }).click();
  await expect(
    agent.getByRole("article", { name: "Test result" }).nth(1),
  ).toContainText("3 passed, 0 failed", {
    timeout: 30_000,
  });
  await expect(
    agent.getByRole("status").filter({ hasText: "Ready" }),
  ).toBeVisible({ timeout: 30_000 });

  // The record is on the server: a reload shows the same conversation.
  await page.reload();
  await expect(agent.getByRole("article", { name: "Test result" })).toHaveCount(
    2,
  );
  await expect(
    agent.getByRole("article", { name: "Proposed changes" }),
  ).toHaveCount(2);
  expect(posts.some((path) => path.includes("/patches/"))).toBe(true);
  expect(errors).toEqual([]);
});
