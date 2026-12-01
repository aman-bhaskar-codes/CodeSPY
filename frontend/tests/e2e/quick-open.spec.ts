import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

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
    if (url.includes("/repositories?") || url.endsWith("/repositories"))
      return json({
        items: [
          {
            id: "11111111-1111-4111-8111-111111111111",
            display_name: "demo",
            latest_snapshot_id: "22222222-2222-4222-8222-222222222222",
          },
        ],
        next_cursor: null,
      });
    if (url.includes("/inventory"))
      return json({
        items: [file("f1", "app/auth.py"), file("f2", "app/store.py")],
        next_cursor: null,
      });
    if (url.includes("/ast-facts/files/"))
      return json({
        symbols: [
          {
            name: "login",
            qualified_name: "auth.login",
            kind: "function",
            container: null,
            range: { start_line: 1 },
          },
          {
            name: "logout",
            qualified_name: "auth.logout",
            kind: "function",
            container: null,
            range: { start_line: 20 },
          },
        ],
      });
    if (url.includes("/source-view"))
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

test("Ctrl+P opens a file by name and Ctrl+Shift+O jumps to a symbol", async ({
  page,
}) => {
  await mockApi(page);
  await page.goto(
    "/?repository=11111111-1111-4111-8111-111111111111&snapshot=22222222-2222-4222-8222-222222222222",
  );
  await expect(page.getByRole("tree", { name: "Files" })).toBeVisible();
  await page.getByRole("main").focus();
  await page.keyboard.press("ControlOrMeta+P");
  const box = page.getByRole("combobox", { name: "Go to file" });
  await expect(box).toBeFocused();
  await box.fill("store");
  await expect(page.getByRole("option")).toHaveCount(1);
  await expect(page.getByRole("option")).toContainText("store.py");
  await box.press("Enter");
  await expect(
    page.getByRole("region", { name: "Source of app/store.py" }),
  ).toBeVisible();

  await page.keyboard.press("ControlOrMeta+Shift+O");
  const symbols = page.getByRole("combobox", { name: "Go to symbol" });
  await expect(symbols).toBeFocused();
  await expect(page.getByRole("option")).toHaveCount(2);
  await symbols.fill("logout");
  const results = await new AxeBuilder({ page }).analyze();
  expect(results.violations).toEqual([]);
  await symbols.press("Enter");
  await expect(
    page.getByRole("combobox", { name: "Go to symbol" }),
  ).toHaveCount(0);
});

test("Escape closes the file picker and returns focus to the editor area", async ({
  page,
}) => {
  await mockApi(page);
  await page.goto(
    "/?repository=11111111-1111-4111-8111-111111111111&snapshot=22222222-2222-4222-8222-222222222222",
  );
  await expect(page.getByRole("tree", { name: "Files" })).toBeVisible();
  await page.keyboard.press("ControlOrMeta+P");
  await expect(
    page.getByRole("combobox", { name: "Go to file" }),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("combobox", { name: "Go to file" })).toHaveCount(
    0,
  );
  await expect(page.getByRole("main")).toBeFocused();
});
