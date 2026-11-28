import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

async function authorized(page: Page) {
  await page.route("**/api/v1/**", (route) =>
    route.fulfill({
      contentType: "application/json",
      body: JSON.stringify(
        route.request().url().endsWith("/session")
          ? {
              principal_id: "fixture-only",
              csrf_token: "fixture-only",
              auth_backend: "local_fixture",
              schema_version: 1,
            }
          : { items: [], next_cursor: null },
      ),
    }),
  );
}

test("a shortcut is changed from the dialog, works at once, and is remembered", async ({
  page,
}) => {
  await authorized(page);
  await page.goto("/");
  await page.getByRole("main").focus();
  await page.keyboard.press("ControlOrMeta+,");
  const dialog = page.getByRole("dialog", { name: "Keyboard shortcuts" });
  await expect(dialog).toBeVisible();
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(results.violations).toEqual([]);
  // Rebind the explorer toggle from Ctrl/Cmd+B to Ctrl/Cmd+E.
  await dialog
    .getByRole("button", { name: "Change shortcut for Toggle explorer" })
    .click();
  await page.keyboard.press("ControlOrMeta+E");
  await expect(
    dialog.getByRole("row", { name: /Toggle explorer/ }),
  ).toContainText("(changed)");
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);

  const explorer = page.getByRole("complementary", { name: "Explorer" });
  await page.getByRole("main").focus();
  await page.keyboard.press("ControlOrMeta+B");
  await expect(explorer).toBeVisible(); // the old key no longer does anything
  await page.keyboard.press("ControlOrMeta+E");
  await expect(explorer).toBeHidden();

  await page.reload();
  await page.getByRole("main").focus();
  await page.keyboard.press("ControlOrMeta+E");
  await expect(explorer).toBeVisible();
});
