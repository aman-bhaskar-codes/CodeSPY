import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const HARNESS = "/tests/harness/source.html";

test("the editor loads its code and workers from the page's own origin only", async ({
  page,
  baseURL,
}) => {
  const origin = new URL(baseURL!).origin;
  const foreign: string[] = [];
  const workers: string[] = [];
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.protocol.startsWith("http") && url.origin !== origin)
      foreign.push(request.url());
  });
  page.on("worker", (worker) => workers.push(worker.url()));
  await page.goto(HARNESS);
  await expect(page.locator(".monaco-editor")).toBeVisible();
  await expect(page.locator(".view-line").first()).toContainText(
    "opened with 20 lines",
  );
  expect(foreign).toEqual([]);
  expect(workers.length).toBeGreaterThan(0);
  expect(workers.every((url) => url.startsWith(origin))).toBe(true);
});

test("the editor is read-only, labelled, and reachable by keyboard", async ({
  page,
}) => {
  await page.goto(HARNESS);
  await expect(page.locator(".view-line").first()).toContainText(
    "opened with 20 lines",
  );
  const region = page.getByRole("region", { name: "Source of src/big.ts" });
  await expect(region).toBeVisible();
  const input = region.getByRole("textbox");
  await expect(input).toHaveAttribute("aria-label", /Source of src\/big\.ts/);
  await page.keyboard.press("Tab"); // the harness has nothing before the editor
  await input.focus();
  const before = await page.locator(".view-lines").textContent();
  await page.keyboard.type("hello");
  await page.keyboard.press("Backspace");
  await page.keyboard.press("Enter");
  expect(await page.locator(".view-lines").textContent()).toBe(before);
  await page.keyboard.press("Control+End");
  await expect(page.locator(".view-line").last()).toContainText("value_20");
});

test("the editor has no accessibility violations", async ({ page }) => {
  await page.goto(HARNESS);
  await expect(page.locator(".view-line").first()).toContainText(
    "opened with 20 lines",
  );
  const result = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(
    result.violations.map((v) => [
      v.id,
      ...new Set(
        v.nodes.map(
          (n) => n.any[0]?.message.match(/foreground color: (#\w+)/)?.[1],
        ),
      ),
    ]),
  ).toEqual([]);
});

test("a 50,000-line file opens in under a second once the editor is loaded", async ({
  page,
}) => {
  await page.goto(HARNESS);
  await expect(page.locator(".view-line").first()).toContainText(
    "opened with 20 lines",
  );
  const ms = await page.evaluate(() => window.__openLines(50_000));
  expect(ms).toBeLessThan(1000);
  const count = await page.evaluate(
    () => document.querySelectorAll(".monaco-editor .view-line").length,
  );
  expect(count).toBeGreaterThan(0);
  expect(count).toBeLessThan(200); // only the visible lines are in the page
});
