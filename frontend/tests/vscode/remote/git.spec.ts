import { existsSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "@playwright/test";
import { MOD, openWorkbench } from "../connected/support";

const WORKSPACE = process.env.REMOTE_WORKSPACE ?? "";

/** The server's built-in Git extension is active in the remote extension host and drives the container's real git (GH-0 check). */
test("the server's Git extension is active: it lists its commands and initialises a repository in the container", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  await page.keyboard.press(`${MOD}+Shift+P`);
  await page.keyboard.type("Git: Initialize Repository");
  await expect(
    page.getByRole("option", { name: /^Git: Initialize Repository/ }).first(),
  ).toBeVisible({ timeout: 30_000 });
  await page
    .getByRole("option", { name: /^Git: Initialize Repository/ })
    .first()
    .click();
  await page.waitForTimeout(1500);
  // a folder picker may ask which folder: take the first (the workspace)
  if (await page.locator(".quick-input-widget").isVisible()) {
    await page.keyboard.press("Enter");
    await page.waitForTimeout(1000);
    if (
      await page
        .getByRole("button", { name: /Initialize Repository/ })
        .isVisible()
        .catch(() => false)
    ) {
      await page.getByRole("button", { name: /Initialize Repository/ }).click();
    }
  }
  await expect
    .poll(() => existsSync(join(WORKSPACE, ".git", "HEAD")), {
      timeout: 30_000,
    })
    .toBe(true);
});
