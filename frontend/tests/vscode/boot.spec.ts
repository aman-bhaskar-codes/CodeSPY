import { expect, test } from "@playwright/test";

const FORBIDDEN = /Copilot|Visual Studio Code|Code - OSS|Microsoft|vscode\.dev/i;

async function boot(page: import("@playwright/test").Page, path = "/vscode.html") {
  await page.goto(path);
  await page.waitForSelector('html[data-workbench="ready"]', { timeout: 120_000 });
}

test("the workbench boots behind the flag and carries CodeSPY branding only", async ({ page }) => {
  await boot(page, "/vscode.html?shell=vscode");
  await expect(page).toHaveTitle(/CodeSPY/);
  const offOrigin: string[] = [];
  page.on("request", (r) => {
    const u = r.url();
    if (!u.startsWith("http://127.0.0.1") && !u.startsWith("data:") && !u.startsWith("blob:")) offOrigin.push(u);
  });
  // Open the Help menu and the Manage menu: where upstream names usually show.
  await page.keyboard.press("F10").catch(() => {});
  const text = await page.evaluate(() => document.body.innerText);
  expect(text).not.toMatch(FORBIDDEN);
  const labels = await page.evaluate(() =>
    [...document.querySelectorAll("[aria-label],[title]")].map(
      (e) => `${e.getAttribute("aria-label") ?? ""} ${e.getAttribute("title") ?? ""}`,
    ),
  );
  expect(labels.filter((l) => FORBIDDEN.test(l))).toEqual([]);
  expect(offOrigin).toEqual([]);
});

test("the classic shell is chosen with ?shell=classic and the choice is remembered", async ({ page }) => {
  await page.goto("/vscode.html?shell=classic");
  await page.waitForURL((u) => u.pathname === "/");
  expect(await page.evaluate(() => localStorage.getItem("codespy.shell"))).toBe("classic");
});

test("Open Codebase explains both sources and validates a GitHub URL", async ({ page }) => {
  await boot(page);
  await page.keyboard.press("F1");
  const input = page.locator(".quick-input-widget input");
  await input.fill(">CodeSPY: Open Codebase");
  await page.keyboard.press("Enter");

  await expect(page.getByText("Copy a folder into a CodeSPY workspace. Your local files stay in place.")).toBeVisible();
  await page.getByText("Import from GitHub", { exact: true }).click();
  await input.fill("https://example.com/owner/repository");
  await expect(page.getByText("Enter a URL such as https://github.com/owner/repository")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(input).toBeHidden();
});
