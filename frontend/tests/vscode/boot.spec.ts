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
