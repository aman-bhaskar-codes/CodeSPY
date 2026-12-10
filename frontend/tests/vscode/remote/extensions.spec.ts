import { execFileSync } from "node:child_process";
import { expect, test } from "@playwright/test";
import { openWorkbench } from "../connected/support";

/**
 * EX-0: the Extensions view searches CodeSPY's curated gallery (same origin) and installs into the dev container's server, which
 * fetches the package through the gallery's keyed address. Needs GALLERY=1 (scripts/vscode_connected_tests.sh).
 */
const CONTAINER = "codespy-remote-test-server";

test("the Extensions view finds a curated extension and installs it into the dev environment", async ({
  page,
  context,
  baseURL,
}) => {
  test.skip(process.env.GALLERY !== "1", "needs GALLERY=1");
  const offOrigin: string[] = [];
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (
      !["localhost", "127.0.0.1", "codespy-dev"].includes(url.hostname) &&
      url.protocol.startsWith("http")
    )
      offOrigin.push(request.url());
  });
  await openWorkbench(page, context, baseURL!);
  await page.getByRole("tab", { name: /^Extensions/ }).click();
  await page
    .locator(
      ".extensions-viewlet .suggest-input-container, .extensions-search-container",
    )
    .first()
    .click();
  await page.keyboard.type("prettier");
  const item = page
    .locator(".extension-list-item", { hasText: "Prettier" })
    .first();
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
    .toContain("esbenp.prettier-vscode");
  expect(offOrigin, "the page called another origin").toEqual([]);
});
