import { expect, test, type Page } from "@playwright/test";

async function ready(page: Page) {
  await page.goto("/vscode.html");
  await page.waitForSelector('html[data-workbench="ready"]', { timeout: 120_000 });
  await expect(page.locator(".explorer-folders-view .monaco-list-row").first()).toBeVisible();
}

const row = (page: Page, text: string) =>
  page.locator(".explorer-folders-view .monaco-list-row").filter({ has: page.getByText(text, { exact: true }) }).first();

/** VS Code's menus act on mouse-up after a hover, so a bare click is not enough. */
async function chooseMenuItem(page: Page, text: string) {
  const item = page.locator(".monaco-menu .action-item", { hasText: text }).first();
  await item.hover();
  await item.click({ delay: 120 });
}

async function menuOf(page: Page, target: ReturnType<typeof row>) {
  await target.click({ button: "right" });
  await expect(page.locator(".monaco-menu").first()).toBeVisible();
  return page.locator(".monaco-menu .action-label").allInnerTexts();
}

test("the explorer offers Upload and Download on the writable workspace, and not Upload on the snapshot", async ({ page }) => {
  await ready(page);
  const workspaceRoot = row(page, "Workspace");
  const items = await menuOf(page, workspaceRoot);
  expect(items).toContain("Upload...");
  expect(items).toContain("Download...");
  await page.keyboard.press("Escape");
  const snapshot = await menuOf(page, row(page, "Snapshot (read-only)"));
  expect(snapshot).not.toContain("Upload...");
});

test("Upload brings a file in through the browser's chooser and Download hands one back", async ({ page }) => {
  await ready(page);
  await row(page, "Workspace").click({ button: "right" });
  const chooser = page.waitForEvent("filechooser");
  await chooseMenuItem(page, "Upload...");
  const picker = await chooser;
  await picker.setFiles({ name: "uploaded.txt", mimeType: "text/plain", buffer: Buffer.from("hello from upload\n") });
  await expect(row(page, "uploaded.txt")).toBeVisible({ timeout: 20_000 });

  await row(page, "README.md").first().click({ button: "right" });
  const download = page.waitForEvent("download");
  await chooseMenuItem(page, "Download...");
  const file = await download;
  expect(file.suggestedFilename()).toBe("README.md");
});
