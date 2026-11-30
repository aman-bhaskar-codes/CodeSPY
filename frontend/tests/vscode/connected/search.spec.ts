import { expect, test } from "@playwright/test";
import { MOD, openWorkbench } from "./support";

test("Search in Files finds lines in the session's workspace", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  await page.keyboard.press(`${MOD}+Shift+F`);
  await page.keyboard.type("lifetime");
  await page.keyboard.press("Enter");
  const view = page.locator(".search-view");
  await expect(view).toContainText(/\d+ results? in \d+ files?/, {
    timeout: 20_000,
  });
  await expect(view).toContainText("tokens.py");
  await expect(view).toContainText("test_auth.py");
});

test("a search with no match says so", async ({ page, context, baseURL }) => {
  await openWorkbench(page, context, baseURL!);
  await page.keyboard.press(`${MOD}+Shift+F`);
  await page.keyboard.type("zzz-no-such-text-zzz");
  await page.keyboard.press("Enter");
  await expect(page.locator(".search-view")).toContainText("No results found", {
    timeout: 20_000,
  });
});

test("Quick Open finds a file by a loose name and opens it", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  await page.keyboard.press(`${MOD}+P`);
  await page.keyboard.type("tokpy");
  await expect(page.locator(".quick-input-widget")).toContainText("tokens.py", {
    timeout: 15_000,
  });
  await page.keyboard.press("Enter");
  await expect(page).toHaveTitle(/tokens\.py/, { timeout: 15_000 });
});
