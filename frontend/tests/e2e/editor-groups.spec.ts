import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const R = "11111111-1111-4111-8111-111111111111";
const S = "22222222-2222-4222-8222-222222222222";
const file = (id: string, path: string) => ({
  id,
  path,
  eligible: true,
  exclusion_reason: null,
  language: "python",
  size_bytes: 10,
  sha256: "a".repeat(64),
});

async function mockApi(page: Page) {
  await page.route("**/api/v1/**", (route) => {
    const url = route.request().url();
    const json = (body: unknown) =>
      route.fulfill({
        contentType: "application/json",
        body: JSON.stringify(body),
      });
    if (url.endsWith("/session"))
      return json({
        principal_id: "fixture-only",
        csrf_token: "fixture-only",
        auth_backend: "local_fixture",
        schema_version: 1,
      });
    if (new URL(url).pathname.endsWith("/repositories"))
      return json({
        items: [{ id: R, display_name: "demo", latest_snapshot_id: S }],
        next_cursor: null,
      });
    if (url.includes("/inventory"))
      return json({
        items: [file("f1", "a.py"), file("f2", "b.py"), file("f3", "c.py")],
        next_cursor: null,
      });
    if (url.includes("/source-view")) {
      const id = url.match(/files\/(f\d)/)?.[1];
      return json({
        content_text: `# file ${id}\n`,
        representation: "model_safe",
        policy_version: "v1",
        content_sha256: "b".repeat(64),
        is_omitted: false,
      });
    }
    return json({ items: [], next_cursor: null });
  });
}

async function openByName(page: Page, name: string) {
  await page.keyboard.press("ControlOrMeta+P");
  const box = page.getByRole("combobox", { name: "Go to file" });
  await box.fill(name);
  await box.press("Enter");
  await expect(
    page.getByRole("region", { name: `Source of ${name}` }).first(),
  ).toBeVisible();
}

const tabNames = (page: Page) =>
  page
    .getByRole("tab")
    .evaluateAll((els) => els.map((e) => e.textContent?.trim()));

test("Ctrl+\\ splits the editor, new files open in the focused group, and the split closes", async ({
  page,
}) => {
  await mockApi(page);
  await page.goto(`/?repository=${R}&snapshot=${S}`);
  await expect(page.getByRole("tree", { name: "Files" })).toBeVisible();
  await openByName(page, "a.py");
  await page.keyboard.press("ControlOrMeta+\\");
  await expect(
    page.getByRole("region", { name: "Source of a.py" }),
  ).toHaveCount(2);
  await openByName(page, "b.py");
  await expect(
    page.getByRole("region", { name: "Source of a.py" }),
  ).toHaveCount(1);
  await expect(
    page.getByRole("region", { name: "Source of b.py" }),
  ).toHaveCount(1);
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(results.violations).toEqual([]);
  await page.getByRole("button", { name: "Close split editor" }).click();
  await expect(page.getByRole("region", { name: /Source of/ })).toHaveCount(1);
});

test("tabs reorder with the keyboard and by dragging", async ({ page }) => {
  await mockApi(page);
  await page.goto(`/?repository=${R}&snapshot=${S}`);
  await expect(page.getByRole("tree", { name: "Files" })).toBeVisible();
  for (const n of ["a.py", "b.py", "c.py"]) await openByName(page, n);
  expect(await tabNames(page)).toEqual(
    expect.arrayContaining(["a.py", "b.py", "c.py"]),
  );
  const order = async () =>
    (await tabNames(page)).filter((n) => n?.endsWith(".py"));
  expect(await order()).toEqual(["a.py", "b.py", "c.py"]);
  await page.getByRole("tab", { name: "c.py" }).focus();
  await page.keyboard.press("Control+Shift+ArrowLeft");
  expect(await order()).toEqual(["a.py", "c.py", "b.py"]);
  await page
    .getByRole("tab", { name: "a.py" })
    .dragTo(page.getByRole("tab", { name: "b.py" }));
  expect(await order()).toEqual(["c.py", "b.py", "a.py"]);
});

test("dropping a tab on the editor opens it in a split", async ({ page }) => {
  await mockApi(page);
  await page.goto(`/?repository=${R}&snapshot=${S}`);
  await expect(page.getByRole("tree", { name: "Files" })).toBeVisible();
  await openByName(page, "a.py");
  await openByName(page, "b.py");
  await page
    .getByRole("tab", { name: "a.py" })
    .dragTo(page.getByRole("region", { name: "Source of b.py" }));
  await expect(
    page.getByRole("region", { name: "Source of a.py" }),
  ).toHaveCount(1);
  await expect(
    page.getByRole("region", { name: "Source of b.py" }),
  ).toHaveCount(1);
});
