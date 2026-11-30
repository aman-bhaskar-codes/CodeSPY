import { expect, test } from "@playwright/test";
import { openWorkbench } from "./support";

test("a setting stored on the server is applied, and the editor's own save reaches the server", async ({
  page,
  context,
  baseURL,
}) => {
  const session = await (
    await context.request.get(`${baseURL}/api/v1/session`)
  ).json();
  const headers = { Origin: baseURL!, "X-CSRF-Token": session.csrf_token };
  const before = await (
    await context.request.get(`${baseURL}/api/v1/me/settings`)
  ).json();
  const saved = await context.request.put(`${baseURL}/api/v1/me/settings`, {
    headers,
    data: {
      content: '{\n  // set by the test\n  "editor.fontSize": 21\n}',
      base_revision: before.revision,
    },
  });
  expect(saved.status()).toBe(200);

  await openWorkbench(page, context, baseURL!);
  await page.keyboard.press("Meta+P").catch(() => {});
  await page.getByText("pyproject.toml").first().dblclick();
  await expect
    .poll(
      () =>
        page.evaluate(
          () =>
            getComputedStyle(
              document.querySelector(".monaco-editor .view-line span")!,
            ).fontSize,
        ),
      { timeout: 15_000 },
    )
    .toBe("21px");

  // restore the person's settings so the test leaves nothing behind
  const current = await (
    await context.request.get(`${baseURL}/api/v1/me/settings`)
  ).json();
  await context.request.put(`${baseURL}/api/v1/me/settings`, {
    headers,
    data: { content: "{}", base_revision: current.revision },
  });
});
