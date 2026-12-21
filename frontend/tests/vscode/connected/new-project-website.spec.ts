import {
  expect,
  test,
  type BrowserContext,
  type FrameLocator,
  type Locator,
  type Page,
} from "@playwright/test";
import { fs, openWorkbench, showAgent } from "./support";

/**
 * A person makes a New Project in the IDE, hands the agent the wheel, and asks for a minimal website with one sentence.
 * The agent writes it, launches the preview and tests it in a browser by itself; the test only watches and then checks the result.
 * Live model: run it through `scripts/demo_browser_repair.py --website` (synthetic project only).
 */
test("a New Project: the agent builds a minimal website, runs it and tests it on its own", async ({
  page,
  context,
  baseURL,
}) => {
  test.skip(
    process.env.CODESPY_GEMINI_BROWSER_REPAIR !== "1",
    "needs an admission worker and Docker sandbox",
  );
  test.setTimeout(480_000);
  const opened = await openWorkbench(page, context, baseURL!);
  await page.keyboard.press("F1");
  const input = page.locator(".quick-input-widget input");
  await input.fill(">CodeSPY: New Project");
  await page.keyboard.press("Enter");
  await input.fill("Minimal Site");
  await page.keyboard.press("Enter");
  await page.waitForURL(
    (url) => {
      const id = url.searchParams.get("session");
      return id !== null && id !== opened.sessionId;
    },
    { timeout: 65_000 },
  );
  await page.waitForSelector('html[data-workbench="ready"]');
  const sessionId = new URL(page.url()).searchParams.get("session")!;
  const session = await (await context.request.get("/api/v1/session")).json();
  const files = fs(context, {
    sessionId,
    csrf: session.csrf_token,
    origin: baseURL!,
  });

  const composer = await showAgent(page);
  const drives = page.getByRole("switch", { name: "Agent drives" });
  await expect(drives).toBeEnabled({ timeout: 30_000 });
  await drives.click();
  await expect(drives).toBeChecked({ timeout: 10_000 });
  await page.getByRole("checkbox", { name: "Build and preview" }).check();
  // CODESPY_FULL_STACK=1: the agent writes a server too; launching it asks, and the test says yes like a person would.
  const fullStack = process.env.CODESPY_FULL_STACK === "1";
  if (fullStack)
    await page
      .getByRole("combobox", { name: "Project stack" })
      .selectOption("full-stack");
  // CODESPY_REACT=1: the React stack builds src/ offline into public/ and the agent checks the result in a browser.
  const react = process.env.CODESPY_REACT === "1";
  if (react)
    await page
      .getByRole("combobox", { name: "Project stack" })
      .selectOption("react");
  // CODESPY_VAGUE_PROMPT=1: what a person really types, with no file names and no labels to hold on to.
  const vague = process.env.CODESPY_VAGUE_PROMPT === "1";
  await composer.fill(
    react
      ? "Make me a counter app: a heading named Counter, the text Count: 0, and a button named Increment that adds one each time it is pressed."
      : fullStack
        ? "Make me a notes app where I can save notes and they are still there after a reload."
        : vague
          ? "Make me a simple to-do app."
          : "Create a minimal website: one public/index.html with inline CSS and JavaScript and no external assets. " +
            "It has a heading that says Hello from CodeSPY, one short paragraph, and a button named Say hi that shows the message Hi there! when clicked. " +
            "Launch it with the preview tool, then use the browser tool to click the button and assert the message is visible. Finish with a short report.",
  );
  await page.getByRole("button", { name: "Send" }).click();

  type Event = { seq: number; type: string; payload: Record<string, string> };
  const seen: Event[] = [];
  const events = async () => {
    const after = seen.at(-1)?.seq ?? 0;
    const response = await context.request.get(
      `/api/v1/agent-sessions/${sessionId}/events?after=${after}`,
    );
    expect(response.ok()).toBe(true);
    seen.push(...(await response.json()).items);
    return seen;
  };
  const timeline = () =>
    seen
      .filter(
        (event) =>
          !/^(session\.limits|message\.(started|delta))$/.test(event.type),
      )
      .slice(-70)
      .map((event) => {
        const {
          tool,
          status,
          code,
          stop_reason: stop,
          display,
        } = event.payload;
        return [
          event.seq,
          event.type,
          tool,
          status,
          code,
          stop,
          display?.slice(0, 120),
          // A rejected browser step: show what was sent and why, so a bad call can be fixed at its source.
          (status === "invalid" || tool === "run_session_browser_actions") &&
          event.type !== "tool.call.started"
            ? JSON.stringify(event.payload).slice(0, 700)
            : undefined,
        ]
          .filter((part) => part !== undefined)
          .join(" ");
      })
      .join("\n");
  await expect
    .poll(
      async () => {
        if (fullStack) {
          const allow = page.getByRole("button", { name: "Allow once" });
          if (await allow.count()) await allow.first().click();
        }
        const items = await events();
        const error = items.find((event) => event.type === "error");
        if (error) throw new Error(`Agent error: ${error.payload.code}`);
        // The agent may fix the page and check again: the last check is the one that counts.
        const browser = items
          .filter(
            (event) =>
              event.type === "tool.call.proposed" &&
              event.payload.tool === "run_session_browser_actions",
          )
          .at(-1);
        const checked =
          browser &&
          items.find(
            (event) =>
              event.type === "tool.call.completed" &&
              event.payload.tool_call_id === browser.payload.tool_call_id,
          )?.payload.status;
        const finished = items.some(
          (event) =>
            event.type === "session.status" && event.payload.status === "idle",
        );
        return checked === "ok" && finished;
      },
      { timeout: 420_000, intervals: [3_000] },
    )
    .toBe(true)
    .catch((error) => {
      console.log(`last events before the failure:\n${timeline()}`);
      throw error;
    });

  const html = await files.read("public/index.html");
  if (!fullStack)
    await expect(page.getByRole("button", { name: "Allow once" })).toHaveCount(
      0,
    );
  const preview = page.frameLocator('iframe[title="Workspace app preview"]');
  console.log(`run summary:\n${timeline()}`);
  if (react) {
    // A real build: sources in src/, a bundle in public/, and the page does what was asked.
    expect(await files.read("src/App.tsx")).toContain("Increment");
    expect(html).toContain("<script");
    await expect(preview.getByText("Count: 0")).toBeVisible({
      timeout: 30_000,
    });
    await preview.getByRole("button", { name: "Increment" }).click();
    await expect(preview.getByText("Count: 1")).toBeVisible();
  } else if (vague || fullStack) {
    // Whatever the agent chose to build: a real page with something to type into and something to press.
    expect(html.length).toBeGreaterThan(200);
    await openForm(preview);
    await expect(preview.getByRole("button").first()).toBeVisible();
  } else {
    expect(html).toContain("Hello from CodeSPY");
    await expect(
      preview.getByRole("heading", { name: "Hello from CodeSPY" }),
    ).toBeVisible({ timeout: 30_000 });
    await preview.getByRole("button", { name: "Say hi" }).click();
    await expect(preview.getByText("Hi there!")).toBeVisible();
  }
  if (fullStack) {
    // The point of the prompt: what a person saves is still there after a reload.
    const note = `Remember the milk ${Date.now()}`;
    // A notes app may ask for more than one field (a title and a body): fill every one the same way.
    await openForm(preview);
    await fillAll(preview, note);
    await pressSave(preview);
    await expect(preview.getByText(note).first()).toBeVisible({
      timeout: 15_000,
    });
    await page
      .locator('iframe[title="Workspace app preview"]')
      .evaluate((frame: HTMLIFrameElement) => {
        frame.setAttribute("src", frame.getAttribute("src") ?? "");
      });
    await expect(preview.getByText(note).first()).toBeVisible({
      timeout: 30_000,
    });
  }
  if (fullStack && process.env.CODESPY_PILOT === "notes") {
    await notesPilot({ page, context, preview, events, sessionId, composer });
  }
  if (process.env.CODESPY_RECORD_DEMO === "1") await page.waitForTimeout(2500);
});

/** Whatever the agent built: something to type into, possibly behind a button that opens the form. */
async function openForm(preview: FrameLocator) {
  const buttons = preview.getByRole("button");
  await expect(buttons.first()).toBeVisible({ timeout: 30_000 });
  const fields = preview.getByRole("textbox");
  if (!(await fields.first().isVisible())) await buttons.first().click();
  await expect(fields.first()).toBeVisible({ timeout: 30_000 });
}

/** A notes app may ask for more than one field (a title and a body): fill every one the same way. */
async function fillAll(preview: FrameLocator, text: string) {
  const fields = preview.getByRole("textbox");
  for (let index = 0; index < (await fields.count()); index++)
    await fields.nth(index).fill(text);
}

/** The button that stores what was typed: one named like Save or Add, otherwise the first one. */
async function pressSave(preview: FrameLocator) {
  const named = preview.getByRole("button", {
    name: /save|add|create|submit|post/i,
  });
  const target =
    (await named.count()) > 0 ? named : preview.getByRole("button");
  await target.first().click();
}

type PilotArgs = {
  page: Page;
  context: BrowserContext;
  preview: FrameLocator;
  events: () => Promise<
    { seq: number; type: string; payload: Record<string, string> }[]
  >;
  sessionId: string;
  composer: Locator;
};

/**
 * The notes pilot, judged by what an outside evaluator can see and never by what the agent says:
 * a fresh page shows the saved note, a blank submit stores nothing, and a follow-up request adds working search.
 */
async function notesPilot({
  page,
  context,
  preview,
  events,
  composer,
}: PilotArgs) {
  const frame = page.locator('iframe[title="Workspace app preview"]');
  const address = await frame.evaluate((el: HTMLIFrameElement) => el.src);

  // What the app itself lists, read the way its page reads it: the biggest array in any /api/ GET after a reload.
  const storedCount = async () => {
    let largest = 0;
    const onResponse = async (
      response: import("@playwright/test").Response,
    ) => {
      const url = response.url();
      if (!url.includes("/api/") || response.request().method() !== "GET")
        return;
      try {
        const body = await response.json();
        const lists = Array.isArray(body)
          ? [body]
          : Object.values(body ?? {}).filter(Array.isArray);
        for (const list of lists) largest = Math.max(largest, list.length);
      } catch {
        /* not JSON: not a list */
      }
    };
    context.on("response", onResponse);
    await frame.evaluate((el: HTMLIFrameElement) =>
      el.setAttribute("src", el.getAttribute("src") ?? ""),
    );
    await page.waitForTimeout(4_000);
    context.off("response", onResponse);
    return largest;
  };

  // 1. A fresh page, not the one that saved it, shows the note.
  const fresh = await context.newPage();
  await fresh.goto(address);
  await expect(fresh.getByText(/Remember the milk/).first()).toBeVisible({
    timeout: 30_000,
  });
  await fresh.close();

  // 2. A blank submit stores nothing.
  const before = await storedCount();
  expect(before).toBeGreaterThan(0);
  await openForm(preview);
  await fillAll(preview, "   ");
  await pressSave(preview);
  await page.waitForTimeout(1_500);
  expect(await storedCount()).toBe(before);

  // 3. A follow-up request adds search that really filters.
  const idleSeq =
    (await events())
      .filter(
        (event) =>
          event.type === "session.status" && event.payload.status === "idle",
      )
      .at(-1)?.seq ?? 0;
  const idleBefore = (await events()).filter(
    (event) =>
      event.type === "session.status" && event.payload.status === "idle",
  ).length;
  await composer.fill("Add a search box that filters the notes as I type.");
  await page.getByRole("button", { name: "Send" }).click();
  await expect
    .poll(
      async () => {
        const allow = page.getByRole("button", { name: "Allow once" });
        if (await allow.count()) await allow.first().click();
        const items = await events();
        const error = items.filter((event) => event.type === "error").at(-1);
        if (error && !error.payload.code.startsWith("model_rate")) {
          const recent = items
            .filter((event) => event.seq > idleSeq)
            .map((event) =>
              [
                event.seq,
                event.type,
                event.payload.tool,
                event.payload.status,
                event.payload.code,
              ]
                .filter((part) => part !== undefined)
                .join(" "),
            );
          console.log(`follow-up events:\n${recent.join("\n")}`);
          throw new Error(`Agent error: ${error.payload.code}`);
        }
        return items.filter(
          (event) =>
            event.type === "session.status" && event.payload.status === "idle",
        ).length;
      },
      { timeout: 300_000, intervals: [3_000] },
    )
    .toBeGreaterThan(idleBefore);
  await frame.evaluate((el: HTMLIFrameElement) =>
    el.setAttribute("src", el.getAttribute("src") ?? ""),
  );
  const search = preview.getByRole("textbox", { name: /search/i });
  await expect(search).toBeVisible({ timeout: 30_000 });
  await search.fill("zzz-no-such-note");
  await expect(preview.getByText(/Remember the milk/)).toHaveCount(0, {
    timeout: 10_000,
  });
  await search.fill("milk");
  await expect(preview.getByText(/Remember the milk/).first()).toBeVisible({
    timeout: 10_000,
  });
}
