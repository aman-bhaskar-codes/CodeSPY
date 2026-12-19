import { execFileSync } from "node:child_process";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { MOD, openFile, openWorkbench, rows } from "../connected/support";

const CONTAINER = process.env.REMOTE_CONTAINER ?? "codespy-remote-test-server";
const PRETTIER = "esbenp.prettier-vscode";
const VERSION = "12.4.0";

async function openRemoteFile(page: Page, file: string) {
  if (!(await page.locator(".explorer-folders-view").isVisible())) {
    await page.getByRole("tab", { name: /^Explorer/ }).click();
  }
  await expect(rows(page).filter({ hasText: file }).first()).toBeVisible({
    timeout: 30_000,
  });
  await openFile(page, file);
}

async function formatWithPrettier(page: Page, file: string) {
  await openRemoteFile(page, file);
  await page.keyboard.press("F1");
  await page.locator(".quick-input-widget input").fill(">Format Document With");
  await page
    .getByRole("option", { name: /^Format Document With/ })
    .first()
    .click({ timeout: 15_000 });
  await page
    .getByRole("option", { name: /Prettier/ })
    .first()
    .click({
      timeout: 30_000,
    });
  await page.keyboard.press(`${MOD}+S`);
}

async function installCuratedExtension(
  page: Page,
  query: string,
  title: string,
  extensionId: string,
  version: string,
) {
  await page.getByRole("tab", { name: /^Extensions/ }).click();
  await page
    .locator(
      ".extensions-viewlet .suggest-input-container, .extensions-search-container",
    )
    .first()
    .click();
  await page.keyboard.type(query);
  const item = page.locator(".extension-list-item", { hasText: title }).first();
  await expect(item).toBeVisible({ timeout: 60_000 });
  await item.hover();
  await item
    .getByRole("button", { name: /^Install/ })
    .first()
    .click();
  await page
    .getByRole("button", { name: "Trust Publisher & Install" })
    .click({ timeout: 30_000 });
  await expect
    .poll(
      () =>
        execFileSync("docker", [
          "exec",
          CONTAINER,
          "sh",
          "-c",
          "ls /tmp/sd/extensions 2>/dev/null || true",
        ]).toString(),
      { timeout: 120_000, intervals: [2000] },
    )
    .toContain(`${extensionId}-${version}`);
}

test("Prettier installs from the curated gallery and formats after a workbench reload", async ({
  page,
  context,
  baseURL,
}) => {
  test.skip(process.env.GALLERY !== "1", "needs GALLERY=1");
  test.setTimeout(240_000);
  const workspace = process.env.REMOTE_WORKSPACE;
  if (!workspace)
    throw new Error("set REMOTE_WORKSPACE to a disposable fixture directory");
  const before = "const value={answer:42,ok:true}";
  const after = "const value = { answer: 42, ok: true };\n";
  const fixtures = ["prettier-before.js", "prettier-after-reload.js"];
  for (const file of fixtures) writeFileSync(join(workspace, file), before);

  const offOrigin: string[] = [];
  const origin = new URL(baseURL!).origin;
  const iconStatuses: number[] = [];
  page.on("response", (response) => {
    const url = new URL(response.url());
    if (
      url.origin === origin &&
      url.pathname.endsWith("/vscode-remote-resource") &&
      url.searchParams.get("path")?.endsWith(`/${PRETTIER}-${VERSION}/icon.png`)
    ) {
      iconStatuses.push(response.status());
    }
  });
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.protocol.startsWith("http") && url.origin !== origin)
      offOrigin.push(url.origin);
  });
  await openWorkbench(page, context, baseURL!);
  await installCuratedExtension(
    page,
    "prettier",
    "Prettier",
    PRETTIER,
    VERSION,
  );

  for (const [index, file] of fixtures.entries()) {
    if (index) {
      await page.reload();
      await page.waitForSelector('html[data-workbench="ready"]', {
        timeout: 90_000,
      });
    }
    await formatWithPrettier(page, file);
    await expect
      .poll(() => readFileSync(join(workspace, file), "utf8"), {
        timeout: 20_000,
      })
      .toBe(after);
  }
  expect(iconStatuses, "the installed icon uses the session gateway").toContain(
    200,
  );
  expect(offOrigin, "the page called another origin").toEqual([]);
});

test("ESLint reports and clears a workspace diagnostic after a workbench reload", async ({
  page,
  context,
  baseURL,
}) => {
  test.skip(process.env.GALLERY !== "1", "needs GALLERY=1");
  const workspace = process.env.REMOTE_WORKSPACE;
  test.skip(
    !workspace ||
      (process.env.ESLINT_FIXTURE !== "1" &&
        !existsSync(join(workspace, "node_modules/eslint/package.json"))),
    "needs a disposable workspace with its own ESLint 9 installation",
  );
  test.setTimeout(240_000);
  if (!workspace)
    throw new Error("set REMOTE_WORKSPACE to a disposable fixture directory");
  writeFileSync(
    join(workspace, "eslint.config.mjs"),
    'export default [{ files: ["**/*.js"], rules: { "no-unused-vars": "error" } }];\n',
  );
  const file = "eslint-diagnostic.js";
  writeFileSync(join(workspace, file), "const unusedFixture = 42;\n");

  await openWorkbench(page, context, baseURL!);
  await installCuratedExtension(
    page,
    "eslint",
    "ESLint",
    "dbaeumer.vscode-eslint",
    "3.0.34",
  );
  await page.reload();
  await page.waitForSelector('html[data-workbench="ready"]', {
    timeout: 90_000,
  });
  await openRemoteFile(page, file);

  const diagnostic = /'unusedFixture' is assigned a value but never used/;
  await page.keyboard.press(`${MOD}+Shift+M`);
  const problems = page.locator(".markers-panel");
  await expect(problems.getByText(diagnostic)).toBeVisible({ timeout: 60_000 });
  await expect(
    problems.getByText("no-unused-vars", { exact: true }),
  ).toBeVisible();

  await page.locator(".editor-instance .view-lines").first().click();
  await page.keyboard.press(`${MOD}+A`);
  await page.keyboard.insertText("export const unusedFixture = 42;\n");
  await page.keyboard.press(`${MOD}+S`);
  await expect(problems.getByText(diagnostic)).toHaveCount(0, {
    timeout: 30_000,
  });
  await expect
    .poll(() => readFileSync(join(workspace, file), "utf8"))
    .toBe("export const unusedFixture = 42;\n");
});

test("Ruff reports and clears an unused Python import after a workbench reload", async ({
  page,
  context,
  baseURL,
}) => {
  test.skip(process.env.GALLERY !== "1", "needs GALLERY=1");
  test.setTimeout(240_000);
  const workspace = process.env.REMOTE_WORKSPACE;
  if (!workspace)
    throw new Error("set REMOTE_WORKSPACE to a disposable fixture directory");
  const file = "ruff_diagnostic.py";
  writeFileSync(join(workspace, file), "import os\n");

  await openWorkbench(page, context, baseURL!);
  await installCuratedExtension(
    page,
    "ruff",
    "Ruff",
    "charliermarsh.ruff",
    "2026.98.0",
  );
  await page.reload();
  await page.waitForSelector('html[data-workbench="ready"]', {
    timeout: 90_000,
  });
  await openRemoteFile(page, file);

  await page.keyboard.press(`${MOD}+Shift+M`);
  const problems = page.locator(".markers-panel");
  const diagnostic = problems.getByText(/os.*imported but unused/);
  await expect(diagnostic).toBeVisible({ timeout: 60_000 });
  await expect(problems.getByText("F401", { exact: true })).toBeVisible();

  await page.locator(".editor-instance .view-lines").first().click();
  await page.keyboard.press(`${MOD}+A`);
  await page.keyboard.insertText("answer = 42\n");
  await page.keyboard.press(`${MOD}+S`);
  await expect(diagnostic).toHaveCount(0, { timeout: 30_000 });
  await expect
    .poll(() => readFileSync(join(workspace, file), "utf8"))
    .toBe("answer = 42\n");
});

test("YAML validates a document against a local schema after a workbench reload", async ({
  page,
  context,
  baseURL,
}) => {
  test.skip(process.env.GALLERY !== "1", "needs GALLERY=1");
  test.setTimeout(240_000);
  const workspace = process.env.REMOTE_WORKSPACE;
  if (!workspace)
    throw new Error("set REMOTE_WORKSPACE to a disposable fixture directory");

  const schema = "yaml-qualification.schema.json";
  writeFileSync(
    join(workspace, schema),
    JSON.stringify({
      type: "object",
      properties: { replicas: { type: "integer" } },
      required: ["replicas"],
    }),
  );
  const file = "yaml-qualification.yaml";
  const modeline = `# yaml-language-server: $schema=./${schema}\n`;
  writeFileSync(join(workspace, file), `${modeline}replicas: many\n`);

  await openWorkbench(page, context, baseURL!);
  await installCuratedExtension(
    page,
    "@id:redhat.vscode-yaml",
    "YAML",
    "redhat.vscode-yaml",
    "2.1.2026121008",
  );
  await page.reload();
  await page.waitForSelector('html[data-workbench="ready"]', {
    timeout: 90_000,
  });
  await openRemoteFile(page, file);

  await page.keyboard.press(`${MOD}+Shift+M`);
  const problems = page.locator(".markers-panel");
  const diagnostic = problems.getByText(/Incorrect type.*integer/i);
  await expect(diagnostic).toBeVisible({ timeout: 60_000 });

  const corrected = `${modeline}replicas: 3\n`;
  await page.locator(".editor-instance .view-lines").first().click();
  await page.keyboard.press(`${MOD}+A`);
  await page.keyboard.insertText(corrected);
  await page.keyboard.press(`${MOD}+S`);
  await expect(diagnostic).toHaveCount(0, { timeout: 30_000 });
  await expect
    .poll(() => readFileSync(join(workspace, file), "utf8"))
    .toBe(corrected);
});

test("Even Better TOML converts workspace TOML to JSON after a workbench reload", async ({
  page,
  context,
  baseURL,
}) => {
  test.skip(process.env.GALLERY !== "1", "needs GALLERY=1");
  test.setTimeout(240_000);
  const workspace = process.env.REMOTE_WORKSPACE;
  if (!workspace)
    throw new Error("set REMOTE_WORKSPACE to a disposable fixture directory");
  const file = "toml-qualification.toml";
  writeFileSync(join(workspace, file), "answer=42\n");

  await context.grantPermissions(["clipboard-read", "clipboard-write"], {
    origin: new URL(baseURL!).origin,
  });
  await openWorkbench(page, context, baseURL!);
  await installCuratedExtension(
    page,
    "@id:tamasfe.even-better-toml",
    "Even Better TOML",
    "tamasfe.even-better-toml",
    "0.21.2",
  );
  await page.reload();
  await page.waitForSelector('html[data-workbench="ready"]', {
    timeout: 90_000,
  });
  await openRemoteFile(page, file);
  await page.locator(".editor-instance .view-lines").first().click();
  await page.keyboard.press(`${MOD}+A`);
  await page.keyboard.press("F1");
  await page.locator(".quick-input-widget input").fill(">TOML: Copy as JSON");
  await page
    .getByRole("option", { name: /^TOML: Copy as JSON/ })
    .first()
    .click({ timeout: 15_000 });
  await expect
    .poll(
      () =>
        page.evaluate(async () => {
          try {
            return JSON.parse(await navigator.clipboard.readText());
          } catch {
            return null;
          }
        }),
      { timeout: 20_000 },
    )
    .toEqual({ answer: 42 });
});

test("vscode-icons renders a themed Explorer icon through the session gateway", async ({
  page,
  context,
  baseURL,
}) => {
  test.skip(process.env.GALLERY !== "1", "needs GALLERY=1");
  test.setTimeout(240_000);
  const workspace = process.env.REMOTE_WORKSPACE;
  if (!workspace)
    throw new Error("set REMOTE_WORKSPACE to a disposable fixture directory");
  const file = "icons-qualification.ts";
  writeFileSync(join(workspace, file), "export const answer = 42;\n");
  const origin = new URL(baseURL!).origin;
  const iconResponses: number[] = [];
  const offOrigin: string[] = [];
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.protocol.startsWith("http") && url.origin !== origin)
      offOrigin.push(url.origin);
  });
  page.on("response", (response) => {
    const url = new URL(response.url());
    if (
      url.origin === origin &&
      url.pathname.endsWith("/vscode-remote-resource") &&
      url.searchParams
        .get("path")
        ?.endsWith(
          "/vscode-icons-team.vscode-icons-13.0.0/icons/file_type_typescript.svg",
        )
    ) {
      iconResponses.push(response.status());
    }
  });

  await openWorkbench(page, context, baseURL!);
  await installCuratedExtension(
    page,
    "@id:vscode-icons-team.vscode-icons",
    "vscode-icons",
    "vscode-icons-team.vscode-icons",
    "13.0.0",
  );
  await page.reload();
  await page.waitForSelector('html[data-workbench="ready"]', {
    timeout: 90_000,
  });
  await openRemoteFile(page, file);
  await page.keyboard.press("F1");
  await page
    .locator(".quick-input-widget input")
    .fill(">Preferences: File Icon Theme");
  await page
    .getByRole("option", { name: /^Preferences: File Icon Theme/ })
    .first()
    .click({ timeout: 15_000 });
  await page
    .getByRole("option", { name: /^VSCode Icons/i })
    .first()
    .click({
      timeout: 30_000,
    });
  await expect.poll(() => iconResponses, { timeout: 30_000 }).toContain(200);
  expect(offOrigin, "the workbench requested an off-origin resource").toEqual(
    [],
  );
});
