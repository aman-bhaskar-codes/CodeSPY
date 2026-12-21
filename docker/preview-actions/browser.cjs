"use strict";

const { chromium } = require("playwright-core");
const http = require("node:http");
const readline = require("node:readline");
const { once } = require("node:events");

const VIEWPORTS = { mobile: [375, 812], tablet: [768, 1024], desktop: [1280, 800] };
const MAX_REVIEW_BYTES = 150_000;
const MAX_FRAMES = 12;
const MAX_FRAME_BYTES = 30_000;

async function run() {
  const lines = readline.createInterface({ input: process.stdin })[Symbol.asyncIterator]();
  const first = await lines.next();
  if (first.done || first.value.length > 150_000) throw new Error("input limit");
  const { html, actions, live, resources = [] } = JSON.parse(first.value);
  // The page's local files, sent after the first line: only these exact paths are ever served.
  if (!Array.isArray(resources) || resources.length > 100) throw new Error("resource limit");
  const manifest = new Map();
  for (const item of resources) {
    const line = await lines.next();
    if (line.done || typeof item.path !== "string" || !item.path.startsWith("/")) throw new Error("resource");
    const data = Buffer.from(line.value, "base64");
    if (data.length !== item.size || data.length > 3 * 1024 * 1024) throw new Error("resource size");
    manifest.set(item.path, { type: String(item.type), data });
  }
  // Serialize API exchanges so each response is paired with its request.
  let pending = Promise.resolve();
  const apiResponses = [];
  function api(request, response) {
    pending = pending.then(async () => {
      const chunks = [];
      let size = 0;
      for await (const chunk of request) {
        size += chunk.length;
        if (size > 65_536) {
          response.writeHead(413).end();
          return;
        }
        chunks.push(chunk);
      }
      process.stdout.write(JSON.stringify({
        method: request.method, path: request.url,
        body: Buffer.concat(chunks).toString("base64"),
      }) + "\n");
      const reply = JSON.parse((await lines.next()).value);
      if (apiResponses.length < 12) apiResponses.push([request.method, request.url.split("?")[0], reply.status]);
      response.writeHead(reply.status, { "Content-Type": "application/json" })
        .end(Buffer.from(reply.body, "base64"));
    }).catch(() => response.writeHead(502).end());
  }
  const server = http.createServer((request, response) => {
    if (live && request.url.startsWith("/api/") && ["GET", "POST"].includes(request.method)) {
      api(request, response);
      return;
    }
    const served = request.method === "GET" ? manifest.get(request.url.split("?")[0]) : undefined;
    if (served) {
      response.writeHead(200, {
        "Content-Type": served.type, "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
      }).end(served.data);
      return;
    }
    if (request.method !== "GET" || request.url !== "/") {
      response.writeHead(404).end();
      return;
    }
    response.writeHead(200, {
      "Content-Type": "text/html; charset=utf-8",
      "Content-Security-Policy": "sandbox allow-scripts allow-same-origin; default-src 'none'; " +
        (manifest.size > 0
          ? "script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'"
          : "script-src 'unsafe-inline'; style-src 'unsafe-inline'") +
        "; form-action 'none'; base-uri 'none'" + (live ? "; connect-src 'self'" : ""),
    }).end(Buffer.from(html, "base64"));
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const address = "http://127.0.0.1:" + server.address().port + "/";
  let browser;
  try {
    browser = await chromium.launch({
      executablePath: "/usr/bin/chromium",
      chromiumSandbox: true,
      args: ["--disable-setuid-sandbox", "--disable-background-networking"],
    });
    const context = await browser.newContext({
      viewport: { width: 640, height: 400 },
      acceptDownloads: false,
      serviceWorkers: "block",
      permissions: [],
    });
    let blocked = 0;
    let errors = 0;
    await context.route("**/*", (route) => {
      const request = route.request();
      if (request.url() === address && request.method() === "GET" && request.isNavigationRequest()) {
        return route.continue();
      }
      if (request.method() === "GET" && !request.isNavigationRequest() &&
          request.url().startsWith(address) &&
          manifest.has(new URL(request.url()).pathname)) {
        return route.continue();
      }
      if (live && request.url().startsWith(address + "api/") &&
          ["GET", "POST"].includes(request.method()) && !request.isNavigationRequest()) {
        return route.continue();
      }
      blocked += 1;
      return route.abort();
    });
    await context.routeWebSocket(/.*/, (socket) => {
      blocked += 1;
      return socket.close();
    });
    // A renderer can die while many browsers start at once; nothing has run yet, so one retry is safe.
    let page;
    try { page = await context.newPage(); }
    catch (error) {
      if (!/crashed/i.test(String(error && error.message))) throw error;
      page = await context.newPage();
    }
    const apiInFlight = new Set();
    const track = (request) => {
      if (live && request.url().startsWith(address + "api/")) apiInFlight.add(request);
    };
    page.on("request", track);
    page.on("requestfinished", (request) => apiInFlight.delete(request));
    page.on("requestfailed", (request) => apiInFlight.delete(request));
    async function settleApi() {
      if (!live) return;
      for (let attempt = 0; attempt < 50; attempt++) {
        await page.waitForTimeout(50);
        if (apiInFlight.size === 0) return;
      }
      throw new Error("preview API did not settle");
    }
    const devtools = await context.newCDPSession(page);
    devtools.on("Log.entryAdded", ({ entry }) => {
      if (entry.source === "security" && entry.text.includes("Content Security Policy")) {
        blocked += 1;
      }
    });
    await devtools.send("Log.enable");
    context.on("page", (opened) => {
      if (opened !== page) void opened.close().catch(() => undefined);
    });
    page.on("pageerror", () => { errors += 1; });
    page.on("dialog", (dialog) => { void dialog.dismiss().catch(() => undefined); });
    page.setDefaultTimeout(2500);
    await page.goto(address, { waitUntil: "domcontentloaded", timeout: 15000 });
    const outcomes = [];
    const frames = [];
    // One small picture per action, for the person watching; never sent to the model.
    async function snap(index) {
      if (frames.length >= MAX_FRAMES) return;
      try {
        const jpeg = await page.screenshot({ type: "jpeg", quality: 45, timeout: 1500 });
        if (jpeg.length <= MAX_FRAME_BYTES) frames.push({ index, jpeg: jpeg.toString("base64") });
      } catch { /* a missing picture never fails the check */ }
    }
    let failure = null;
    let review = null;
    for (const action of actions) {
      try {
        if (page.url() !== address) throw new Error("navigation blocked");
        if (action.action === "reload") {
          await page.reload({ waitUntil: "domcontentloaded", timeout: 3000 });
        } else if (action.action === "viewport") {
          const size = VIEWPORTS[action.value];
          if (!size) throw new Error("unsupported action");
          await page.setViewportSize({ width: size[0], height: size[1] });
          await page.waitForTimeout(150);
        } else if (action.action === "capture") {
          // One better picture for the model to look at, kept apart from the small timeline frames.
          const size = page.viewportSize();
          let jpeg = null;
          for (const quality of [70, 45]) {
            const shot = await page.screenshot({ type: "jpeg", quality, timeout: 2000 });
            if (shot.length <= MAX_REVIEW_BYTES) { jpeg = shot; break; }
          }
          if (jpeg === null) throw new Error("capture too large");
          review = { jpeg: jpeg.toString("base64"), width: size.width, height: size.height };
        } else if (action.action === "assert_fits") {
          const wide = await page.evaluate(() => {
            const root = document.documentElement;
            return Math.max(root.scrollWidth, document.body ? document.body.scrollWidth : 0) > root.clientWidth + 1;
          });
          if (wide) throw new Error("layout overflow");
        } else if (action.action !== "observe") {
          const target = page.getByRole(action.role, { name: action.name, exact: true });
          if (action.action === "click") await target.click();
          else if (action.action === "fill") await target.fill(action.value);
          else if (action.action === "filter") {
            const value = await target.evaluate((select, requested) => {
              const options = Array.from(select.options);
              return (options.find((option) => option.label === requested)
                ?? options.find((option) => option.value === requested))?.value ?? null;
            }, action.value);
            if (value === null) throw new Error("filter option missing");
            await target.selectOption({ value });
          }
          else if (action.action === "assert_visible") await target.waitFor({ state: "visible" });
          else if (action.action === "assert_hidden") await target.waitFor({ state: "hidden" });
          else throw new Error("unsupported action");
        }
        if (["click", "reload", "filter"].includes(action.action)) await settleApi();
        outcomes.push(action.action);
        await snap(outcomes.length - 1);
      } catch (caught) {
        // A short fixed reason, so the agent can tell a broken page from a wrong step; never raw error text.
        const text = String(caught && caught.message);
        const reason = text.includes("navigation blocked") ? "left_page"
          : text.includes("layout overflow") ? "overflow"
          : text.includes("preview API") ? "api_not_settled"
          : /Timeout/.test(text) && action.action === "reload" ? "reload_timeout"
          : /Timeout/.test(text) ? "not_found"
          : "failed";
        failure = { index: outcomes.length, action: action.action, role: action.role, name: action.name, reason };
        if (reason === "not_found") {
          // The roles and exact names that do exist, so the next attempt can use them instead of guessing.
          try { failure.controls = (await page.locator("body").ariaSnapshot({ timeout: 1000 })).slice(0, 1200); }
          catch { /* the reason alone still stands */ }
        }
        await snap(outcomes.length);
        break;
      }
    }
    const text = (await page.locator("body").innerText()).slice(0, 8192);
    process.stdout.write(JSON.stringify({ outcomes, blocked, errors, text, failure, apiResponses, frames, review }) + "\n");
    await lines.return();
    process.stdin.pause();
  } finally {
    try { if (browser) await browser.close(); }
    finally { server.close(); }
  }
}

run().catch((error) => { console.error(String(error && error.message).slice(0, 300)); process.exitCode = 1; });
