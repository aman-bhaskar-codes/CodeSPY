import { expect, test } from "@playwright/test";
import { openWorkbench, showAgent } from "./support";

/**
 * "Agent drives" in the real workbench, against the local API and its scripted demo agent: the
 * editor follows the agent (the file opens, the terminal appears), no approval card is asked for
 * the edits or the test runs, and Stop hands the session back.
 */

test("with Agent drives on, the editor follows the agent and nothing asks for approval", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  const composer = await showAgent(page);
  const drives = page.getByRole("switch", { name: "Agent drives" });
  await expect(drives).toBeEnabled({ timeout: 30_000 });
  await expect(drives).not.toBeChecked({ timeout: 10_000 });
  await drives.click();
  await expect(drives).toBeChecked({ timeout: 10_000 });

  await composer.click();
  await composer.fill("Fix the token lifetime off by one");
  await page.getByRole("button", { name: "Send" }).click();

  await expect(page.getByText("All the tests pass").first()).toBeVisible({
    timeout: 60_000,
  });
  // the editor followed the agent: it opened the file the agent pointed at
  await expect(
    page.locator(".tabs-container .tab", { hasText: "auth.py" }).first(),
  ).toBeVisible({
    timeout: 15_000,
  });
  // and the terminal panel was shown, with the agent's own terminal for the test run
  await expect(page.getByRole("tab", { name: /^Terminal/ })).toHaveAttribute(
    "aria-selected",
    "true",
    { timeout: 15_000 },
  );
  await expect(page.getByLabel(/Agent: pytest/).first()).toBeAttached({
    timeout: 15_000,
  });
  // no card asked the person for anything
  await expect(page.getByRole("button", { name: "Allow once" })).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: /^Apply \d+ of \d+/ }),
  ).toHaveCount(0);
});

test("Stop hands the session back at once", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  const composer = await showAgent(page);
  const drives = page.getByRole("switch", { name: "Agent drives" });
  await expect(drives).toBeEnabled({ timeout: 30_000 });
  await drives.click();
  await expect(drives).toBeChecked({ timeout: 10_000 });
  await composer.click();
  await composer.fill("Fix the token lifetime off by one");
  await page.getByRole("button", { name: "Send" }).click();
  const stop = page.getByRole("button", { name: "Stop", exact: true }).first();
  await expect(stop).toBeVisible({ timeout: 15_000 });
  const started = Date.now();
  await stop.click();
  await expect(drives).not.toBeChecked({ timeout: 5_000 });
  expect(Date.now() - started).toBeLessThan(5_000);
  await expect(page.getByText("All the tests pass")).toHaveCount(0);
});
