import { expect, test } from "@playwright/test";
import { MOD, openFile, openWorkbench, showAgent } from "../connected/support";

test("manual editor changes reach the preview served by the integrated shell", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  const demoPause = async () => {
    if (process.env.CODESPY_RECORD_DEMO === "1")
      await page.waitForTimeout(1300);
  };
  await showAgent(page);
  const actions = page.getByRole("group", { name: "Workspace actions" });
  await actions.getByRole("button", { name: "New file" }).click();
  await expect(page.getByRole("tab", { name: /Untitled-1/ })).toBeVisible();
  await actions.getByRole("button", { name: "Terminal", exact: true }).click();
  const workspace = page.getByRole("option", { name: /^Workspace(,|$)/ });
  if (await workspace.isVisible()) await workspace.click();
  const shell = page.locator(".xterm-rows:visible").first();
  await expect(shell).toContainText("/workspace", { timeout: 30_000 });
  await page.locator(".terminal-wrapper:visible").first().click();
  await page.keyboard.type(
    `printf '%s\\n' '<!doctype html>' '<style>body{font:18px system-ui;padding:24px;background:#edf5ff;color:#132c48}h1{color:#1750a0}</style>' '<h1>Workspace preview</h1>' '<button onclick="this.textContent=\`App is interactive\`">Try the app</button>' > index.html`,
  );
  await page.keyboard.press("Enter");
  await page.keyboard.type("python3 -m http.server 3001 --bind 127.0.0.1");
  await page.keyboard.press("Enter");
  await expect(shell).toContainText("Serving HTTP");
  await openFile(page, "index.html");
  const codeTab = page.getByRole("tab", { name: /index\.html/ });
  await expect(codeTab).toBeVisible();

  await demoPause();
  await actions.getByRole("button", { name: "Live preview" }).click();
  const address = page.locator(".quick-input-widget input:visible");
  await address.fill("3001/index.html", { timeout: 15_000 });
  await address.press("Enter");
  await expect(
    page.getByRole("tab", { name: /Live Preview · 3001/ }),
  ).toBeVisible();
  const preview = page.frameLocator('iframe[title="Workspace app preview"]');
  await expect(
    preview.getByRole("heading", { name: "Workspace preview" }),
  ).toBeVisible();
  await preview.getByRole("button", { name: "Try the app" }).click();
  await expect(
    preview.getByRole("button", { name: "App is interactive" }),
  ).toBeVisible();
  const previewUrl = new URL(
    page
      .frames()
      .find((frame) => frame.url().endsWith("/index.html"))!
      .url(),
  );
  expect(previewUrl.origin).not.toBe(baseURL);
  expect(context.pages()).toEqual([page]);
  await expect(
    page.getByRole("checkbox", { name: "Refresh on save" }),
  ).toBeChecked();
  await demoPause();

  await codeTab.click();
  await page.locator(".monaco-editor .view-lines:visible").first().click();
  await page.keyboard.press(`${MOD}+End`);
  await page.keyboard.type("\n<p>Edited by hand in CodeSPY</p>");
  await page.keyboard.press(`${MOD}+S`);
  await expect(preview.locator("body")).toContainText(
    "Edited by hand in CodeSPY",
  );
  await expect(
    page.getByRole("region", { name: "Agent conversation" }),
  ).toBeVisible();
  await demoPause();

  await page.getByRole("checkbox", { name: "Refresh on save" }).uncheck();
  await codeTab.click();
  await page.locator(".monaco-editor .view-lines:visible").first().click();
  await page.keyboard.press(`${MOD}+End`);
  await page.keyboard.type("\n<p>Manual refresh also works</p>");
  await page.keyboard.press(`${MOD}+S`);
  await expect(preview.locator("body")).not.toContainText(
    "Manual refresh also works",
  );
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await expect(preview.locator("body")).toContainText(
    "Manual refresh also works",
  );
  await demoPause();
});
