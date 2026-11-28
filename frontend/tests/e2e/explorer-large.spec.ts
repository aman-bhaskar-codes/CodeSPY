import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const R = "11111111-1111-4111-8111-111111111111";
const S = "22222222-2222-4222-8222-222222222222";
const TOTAL = 2000;

async function mockLarge(page: Page) {
  await page.route("**/api/v1/**", (route) => {
    const url = new URL(route.request().url());
    const json = (body: unknown) =>
      route.fulfill({
        contentType: "application/json",
        body: JSON.stringify(body),
      });
    if (url.pathname.endsWith("/session"))
      return json({
        principal_id: "fixture-only",
        csrf_token: "fixture-only",
        auth_backend: "local_fixture",
        schema_version: 1,
      });
    if (url.pathname.endsWith("/repositories"))
      return json({
        items: [{ id: R, display_name: "big", latest_snapshot_id: S }],
        next_cursor: null,
      });
    if (url.pathname.includes("/inventory")) {
      const from = Number(url.searchParams.get("after") ?? 0);
      const items = Array.from({ length: 50 }, (_, i) => {
        const n = from + i;
        return {
          id: `f${n}`,
          path: `file${String(n).padStart(5, "0")}.py`,
          eligible: true,
          exclusion_reason: null,
          language: "python",
          size_bytes: 1,
          sha256: "a".repeat(64),
        };
      });
      return json({
        items,
        next_cursor: from + 50 < TOTAL ? String(from + 50) : null,
      });
    }
    return json({ items: [], next_cursor: null });
  });
}

test("a 2,000-file explorer keeps a small DOM and stays keyboard-reachable", async ({
  page,
}) => {
  await mockLarge(page);
  await page.goto(`/?repository=${R}&snapshot=${S}`);
  const tree = page.getByRole("tree", { name: "Files" });
  await expect(tree).toBeVisible();
  // Load every page; the button reads "Loading…" between pages, so click only when it says "Load more files".
  const more = page.getByRole("button", { name: "Load more files" });
  for (let loaded = 50; loaded < TOTAL; loaded += 50) {
    await more.click();
    await expect(
      page.getByText(new RegExp(`${loaded + 50} files listed`)),
    ).toBeVisible();
  }
  const rendered = await tree.getByRole("treeitem").count();
  expect(rendered).toBeLessThan(120);

  await tree.getByRole("treeitem").first().focus();
  await page.keyboard.press("End");
  const last = tree.getByRole("treeitem", { name: "file01999.py" });
  await expect(last).toBeFocused();
  expect(await tree.getByRole("treeitem").count()).toBeLessThan(120);
  await page.keyboard.press("Home");
  await expect(
    tree.getByRole("treeitem", { name: "file00000.py" }),
  ).toBeFocused();
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(results.violations).toEqual([]);
});
