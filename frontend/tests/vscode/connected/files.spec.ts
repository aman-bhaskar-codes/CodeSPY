import { expect, test } from "@playwright/test";
import {
  expandFolder,
  fs,
  MOD,
  openFile,
  openWorkbench,
  rows,
  setSettings,
} from "./support";

test("the Explorer shows the session's workspace, and an edit is saved to the server", async ({
  page,
  context,
  baseURL,
}) => {
  const opened = await openWorkbench(page, context, baseURL!);
  const files = fs(context, opened);
  await expect(
    rows(page).filter({ hasText: "pyproject.toml" }).first(),
  ).toBeVisible();
  expect(await files.dir()).toEqual(
    expect.arrayContaining(["backend", "pyproject.toml"]),
  );

  await openFile(page, "pyproject.toml");
  await page.keyboard.press(`${MOD}+End`);
  await page.keyboard.type("\n# edited in the workbench");
  await expect
    .poll(() => files.read("pyproject.toml"), { timeout: 15_000 })
    .toContain("# edited in the workbench");
});

test("a file another writer changed is not overwritten by a stale save: VS Code's conflict flow appears", async ({
  page,
  context,
  baseURL,
}) => {
  // Auto save would save the edit before the other writer's change arrives; turn it off so the edit stays unsaved.
  const restore = await setSettings(
    context,
    baseURL!,
    '{ "files.autoSave": "off" }',
  );
  const opened = await openWorkbench(page, context, baseURL!);
  const files = fs(context, opened);
  await openFile(page, "pyproject.toml");
  await page.keyboard.press(`${MOD}+End`);
  await page.keyboard.type("mine");
  const etag = await files.etag("pyproject.toml");
  const original = await files.read("pyproject.toml");
  expect(
    (
      await files.write("pyproject.toml", `${original}# another writer\n`, etag)
    ).status(),
  ).toBe(200);
  await page.waitForTimeout(2500); // the revision reaches the workbench's watcher
  await page.keyboard.press(`${MOD}+S`);
  await expect(page.getByText("Compare", { exact: true }).first()).toBeVisible({
    timeout: 20_000,
  });
  await expect(
    page.getByText("Overwrite", { exact: true }).first(),
  ).toBeVisible();
  expect(await files.read("pyproject.toml")).toContain("# another writer"); // nothing was overwritten
  expect(await files.read("pyproject.toml")).not.toContain("mine");
  await page.getByText("Overwrite", { exact: true }).first().click();
  await expect
    .poll(() => files.read("pyproject.toml"), { timeout: 15_000 })
    .toContain("mine");
  await restore();
});

test("a file created by another writer appears without a refresh", async ({
  page,
  context,
  baseURL,
}) => {
  const opened = await openWorkbench(page, context, baseURL!);
  const files = fs(context, opened);
  expect((await files.write("from-another-tab.txt", "hi\n")).status()).toBe(
    200,
  );
  await expect(
    rows(page).filter({ hasText: "from-another-tab.txt" }).first(),
  ).toBeVisible({ timeout: 20_000 });
});

test("new file, rename and delete reach the server", async ({
  page,
  context,
  baseURL,
}) => {
  const opened = await openWorkbench(page, context, baseURL!);
  const files = fs(context, opened);

  await expandFolder(page, "backend");
  await rows(page)
    .filter({ has: page.getByText("backend", { exact: true }) })
    .first()
    .click({ button: "right" });
  const item = page.getByRole("menuitem", { name: /^New File/ });
  await item.hover();
  await item.click({ delay: 120 });
  const name = page.locator(`input[aria-label^="Type file name"]`);
  await name.waitFor();
  await name.fill("notes.md");
  await page.keyboard.press("Enter");
  await expect
    .poll(() => files.dir("backend"), { timeout: 15_000 })
    .toContain("notes.md");

  await rows(page)
    .filter({ has: page.getByText("notes.md", { exact: true }) })
    .first()
    .click({ button: "right" });
  await page.getByRole("menuitem", { name: /^Rename/ }).click();
  await page.keyboard.press(`${MOD}+A`);
  await page.keyboard.type("renamed.md");
  await page.keyboard.press("Enter");
  await expect
    .poll(() => files.dir("backend"), { timeout: 15_000 })
    .toContain("renamed.md");
  expect(await files.dir("backend")).not.toContain("notes.md");

  await rows(page)
    .filter({ has: page.getByText("renamed.md", { exact: true }) })
    .first()
    .click({ button: "right" });
  const del = page.getByRole("menuitem", { name: /^Delete Permanently/ });
  await del.hover();
  await del.click({ delay: 120 });
  const confirm = page.getByRole("button", { name: /^Delete/ });
  if (await confirm.isVisible({ timeout: 3000 }).catch(() => false))
    await confirm.click();
  await expect
    .poll(() => files.dir("backend"), { timeout: 15_000 })
    .not.toContain("renamed.md");
});

test("folders expand to the files below them", async ({
  page,
  context,
  baseURL,
}) => {
  await openWorkbench(page, context, baseURL!);
  await expandFolder(page, "backend");
  await expandFolder(page, "app");
  await expect(
    rows(page).filter({ hasText: "tokens.py" }).first(),
  ).toBeVisible();
});
