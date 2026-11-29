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

async function runCommand(page: Page, title: string) {
  await page.keyboard.press("ControlOrMeta+Shift+P");
  await page.keyboard.type(title);
  const first = page.locator(".quick-input-list .monaco-list-row").first();
  await expect(first).toContainText(title);
  await page.keyboard.press("Enter");
}

test("a custom view mounts the existing React agent panel under the workbench override", async ({ page }) => {
  await ready(page);
  await runCommand(page, "Toggle Secondary Side Bar Visibility");
  const view = page.locator(".part.auxiliarybar");
  await expect(view).toBeVisible();
  await expect(view.getByRole("article", { name: "Agent said" }).first()).toBeVisible({ timeout: 20_000 });
  await expect(view.getByLabel("Message the agent")).toBeVisible();
});

test("a custom editor opens the existing React report view from a file in the explorer", async ({ page }) => {
  await ready(page);
  await row(page, "architecture.codespy-report").first().dblclick();
  const report = page.getByRole("region", { name: "Architecture report" });
  await expect(report).toBeVisible({ timeout: 20_000 });
  await expect(report.getByRole("heading", { name: "Architecture Summary" })).toBeVisible();
});

test("the Terminal view runs on the CodeSPY terminal backend", async ({ page }) => {
  const received: string[] = [];
  await page.routeWebSocket(/\/agent-sessions\/[^/]+\/terminal/, (ws) => {
    ws.send(Buffer.from("demo$ "));
    ws.onMessage((message) => {
      if (typeof message === "string") return;
      const text = message.toString();
      received.push(text);
      ws.send(Buffer.from(text === "\r" ? "\r\nran it\r\ndemo$ " : text));
    });
  });
  await ready(page);
  await runCommand(page, "Terminal: Create New Terminal");
  // A multi-root window asks where the terminal should start: VS Code's own picker.
  await expect(page.getByPlaceholder("Select current working directory for new terminal")).toBeVisible();
  await page.keyboard.press("Enter");
  const rows = page.locator(".terminal-wrapper .xterm-rows");
  await expect(rows).toContainText("demo$", { timeout: 20_000 });
  await page.keyboard.type("ls");
  await page.keyboard.press("Enter");
  await expect(rows).toContainText("ran it");
  expect(received.join("")).toContain("ls");
});
