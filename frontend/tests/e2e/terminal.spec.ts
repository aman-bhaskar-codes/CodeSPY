import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type WebSocketRoute } from "@playwright/test";

const SESSION = "10000000-0000-4000-8000-0000000000c1";

async function authorized(page: Page) {
  await page.route("**/api/v1/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/agent-sessions") || path.includes("/agent-sessions/"))
      return route.fallback();
    return route.fulfill({
      contentType: "application/json",
      body: JSON.stringify(
        path.endsWith("/session")
          ? {
              principal_id: "fixture-only",
              csrf_token: "fixture-only",
              auth_backend: "local_fixture",
              schema_version: 1,
            }
          : { items: [], next_cursor: null },
      ),
    });
  });
}

/** A stand-in for the server's terminal: prints a prompt, echoes keys and ends on `exit`. */
function fakeShell(page: Page) {
  const sockets: WebSocketRoute[] = [];
  const received: string[] = [];
  const resizes: unknown[] = [];
  void page.routeWebSocket(/\/agent-sessions\/[^/]+\/terminal/, (ws) => {
    sockets.push(ws);
    let line = "";
    ws.send(Buffer.from("demo$ "));
    ws.onMessage((message) => {
      if (typeof message === "string") {
        resizes.push(JSON.parse(message));
        return;
      }
      const text = message.toString();
      received.push(text);
      for (const ch of text) {
        if (ch === "\r") {
          const command = line;
          line = "";
          if (command === "exit") {
            ws.send(JSON.stringify({ type: "exit", code: 3, ended_by: null }));
            void ws.close({ code: 1000 });
            return;
          }
          ws.send(Buffer.from(`\r\nran ${command}\r\ndemo$ `));
        } else {
          line += ch;
          ws.send(Buffer.from(ch));
        }
      }
    });
  });
  return { sockets, received, resizes };
}

async function open(page: Page) {
  await authorized(page);
  const started = await page.request.post("/__fake-agent/start/coding");
  expect(started.status()).toBe(202);
  await page.goto(`/?agent=${SESSION}`);
  await expect(
    page.getByRole("complementary", { name: "Agent" }),
  ).toBeVisible();
}

test("a terminal runs commands, survives switching panel views, and ends cleanly", async ({
  page,
}) => {
  const shell = fakeShell(page);
  await open(page);
  await page.getByRole("main").focus();
  await page.keyboard.press("Control+Backquote");
  await expect(
    page.getByRole("tab", { name: "Terminal", exact: true }),
  ).toHaveAttribute("aria-selected", "true");
  await page.getByRole("button", { name: "New terminal" }).click();
  const screen = page.getByRole("region", { name: "Terminal 1", exact: true });
  await expect(screen).toBeVisible();
  await expect(page.locator(".xterm-accessibility")).toContainText("demo$");
  // The keyboard goes to the shell.
  await page.locator(".xterm-helper-textarea").focus();
  await page.keyboard.type("ls");
  await page.keyboard.press("Enter");
  await expect(page.locator(".xterm-accessibility")).toContainText("ran ls");
  expect(shell.received.join("")).toContain("ls\r");
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(results.violations.map((v) => v.id)).toEqual([]);

  // Another panel view and a closed panel do not end the shell.
  await page.getByRole("tab", { name: "Problems" }).click();
  await page.keyboard.press("Control+J");
  await page.keyboard.press("Control+J");
  await page.getByRole("tab", { name: "Terminal", exact: true }).click();
  await expect(page.locator(".xterm-accessibility")).toContainText("ran ls");
  expect(shell.sockets).toHaveLength(1);

  // F6 leaves the terminal instead of trapping the keyboard.
  await page.locator(".xterm-helper-textarea").focus();
  await page.keyboard.press("F6");
  await expect(page.locator(".xterm-helper-textarea")).not.toBeFocused();

  await page.locator(".xterm-helper-textarea").focus();
  await page.keyboard.type("exit");
  await page.keyboard.press("Enter");
  await expect(page.getByText("Ended with exit status 3.")).toBeVisible();
  await expect(
    page.getByRole("tab", { name: /Terminal 1 \(ended\)/ }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Close tab" }).click();
  await expect(page.getByRole("tab", { name: /Terminal 1/ })).toHaveCount(0);
});

test("a second terminal is its own shell, a third is refused, and Kill ends one", async ({
  page,
}) => {
  const shell = fakeShell(page);
  await open(page);
  await page.getByRole("main").focus();
  await page.keyboard.press("Control+Backquote");
  await page.getByRole("button", { name: "New terminal" }).click();
  await page.getByRole("button", { name: "New terminal" }).click();
  await expect(page.getByRole("tab", { name: /Terminal \d/ })).toHaveCount(2);
  await expect.poll(() => shell.sockets.length).toBe(2);
  await page.getByRole("button", { name: "New terminal" }).click();
  await expect(page.getByText(/can have 2 terminals/)).toBeVisible();
  await page.getByRole("button", { name: "Kill" }).click();
  await expect(page.getByText("Ended.", { exact: true })).toBeVisible();
  await expect(page.getByRole("tab", { name: /\(ended\)/ })).toHaveCount(1);
});
