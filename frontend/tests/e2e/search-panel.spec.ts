import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const R = "11111111-1111-4111-8111-111111111111";
const S = "22222222-2222-4222-8222-222222222222";

async function mockApi(page: Page) {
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
        items: [{ id: R, display_name: "demo", latest_snapshot_id: S }],
        next_cursor: null,
      });
    if (url.pathname.endsWith("/inventory"))
      return json({
        items: [
          {
            id: "f1",
            path: "app/auth.py",
            eligible: true,
            exclusion_reason: null,
            language: "python",
            size_bytes: 1,
            sha256: "a".repeat(64),
          },
        ],
        next_cursor: null,
      });
    if (url.pathname.endsWith("/search/lexical"))
      return json({
        hits: [
          {
            chunk_id: "c1",
            file_id: "f1",
            file_path: "app/auth.py",
            start_line: 12,
            snippet: "def login(user):",
          },
        ],
        lexical_availability: "available",
        omitted_count: 0,
      });
    if (url.pathname.endsWith("/source-view"))
      return json({
        content_text:
          Array.from({ length: 30 }, (_, i) => `line ${i + 1}`).join("\n") +
          "\n",
        representation: "model_safe",
        policy_version: "v1",
        content_sha256: "b".repeat(64),
        is_omitted: false,
      });
    return json({ items: [], next_cursor: null });
  });
}

test("Ctrl+Shift+F focuses Find in files, and a hit opens its file", async ({
  page,
}) => {
  await mockApi(page);
  await page.goto(`/?repository=${R}&snapshot=${S}`);
  await expect(page.getByRole("tree", { name: "Files" })).toBeVisible();
  await page.getByRole("main").focus();
  await page.keyboard.press("ControlOrMeta+Shift+F");
  const box = page.getByRole("searchbox", { name: "Find in files" });
  await expect(box).toBeFocused();
  await box.fill("login");
  await box.press("Enter");
  await expect(page.getByText("1 match.")).toBeVisible();
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(results.violations).toEqual([]);
  await page.getByRole("button", { name: /app\/auth\.py:12/ }).click();
  await expect(
    page.getByRole("region", { name: "Source of app/auth.py" }),
  ).toBeVisible();
});
