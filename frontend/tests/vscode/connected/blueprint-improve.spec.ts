import { expect, test } from "@playwright/test";
import { fs, REPOSITORY, showAgent, SNAPSHOT } from "./support";

test("Workbench Blueprint selection reaches Plan mode and preserves edit approval", async ({
  page,
  context,
  baseURL,
}) => {
  test.skip(
    process.env.CODESPY_BLUEPRINT_E2E !== "1",
    "needs a published Blueprint fixture",
  );
  await page.goto(
    `/?shell=classic&repository=${REPOSITORY}&snapshot=${SNAPSHOT}`,
  );
  await page.getByRole("link", { name: "Structure", exact: true }).click();
  const manifest = page
    .getByRole("listitem")
    .filter({ hasText: "pyproject.toml declares" });
  await manifest.getByRole("button", { name: "Select for Improve" }).click();
  await page
    .getByRole("textbox", { name: "Improve instruction" })
    .fill("Write a module guide");
  await page
    .getByRole("button", { name: "Start Improve in Plan mode" })
    .click();
  await page.waitForURL(
    (url) => url.pathname === "/vscode.html" && url.searchParams.has("session"),
  );
  await page.waitForSelector('html[data-workbench="ready"]', {
    timeout: 90_000,
  });
  const sessionId = new URL(page.url()).searchParams.get("session")!;
  const session = await (await context.request.get("/api/v1/session")).json();
  const files = fs(context, {
    sessionId,
    csrf: session.csrf_token,
    origin: baseURL!,
  });
  await showAgent(page);
  const planApproval = page.getByRole("button", { name: "Approve plan" });
  await expect(planApproval).toBeVisible();
  const initial = await (
    await context.request.get(`/api/v1/agent-sessions/${sessionId}`)
  ).json();
  expect(initial.mode).toBe("plan");
  expect(await files.dir()).not.toContain("GUIDE.md");
  await planApproval.click();
  await page
    .getByRole("region", { name: "Approval needed" })
    .getByRole("button", { name: "Review changes" })
    .click();
  expect(await files.dir()).not.toContain("GUIDE.md");
  await page.getByRole("button", { name: /^Apply \d+ of \d+/ }).click();
  await expect.poll(() => files.read("GUIDE.md")).toContain("# Module guide");
});
