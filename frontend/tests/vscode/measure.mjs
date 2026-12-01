// VSC-0 measurements against the production build served by `vite preview` (port 5201).
// Usage: node tests/vscode/measure.mjs [csp] [policy-override]
import { chromium } from "@playwright/test";
import { constants, brotliCompressSync, gzipSync } from "node:zlib";
import { existsSync, readFileSync } from "node:fs";

const ORIGIN = "http://127.0.0.1:5201";
export const BASE_POLICY = process.env.CSP ??
  "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; worker-src 'self' blob:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'";

const mode = process.argv[2] ?? "perf";
const browser = await chromium.launch({ channel: "chrome", headless: true });

async function run({ csp }) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const page = await context.newPage();
  const violations = [];
  const offOrigin = [];
  const bodies = [];
  await page.addInitScript(() => {
    window.__csp = [];
    document.addEventListener("securitypolicyviolation", (e) =>
      window.__csp.push(`${e.violatedDirective} | ${e.blockedURI} | ${(e.sample || "").slice(0, 60)}`));
  });
  page.on("console", (m) => { if (/Content[- ]Security[- ]Policy|Trusted ?Types/i.test(m.text())) violations.push(m.text().slice(0, 300)); });
  page.on("pageerror", (e) => violations.push("pageerror: " + e.message.slice(0, 200)));
  page.on("request", (r) => { const u = r.url(); if (!u.startsWith(ORIGIN) && !u.startsWith("data:") && !u.startsWith("blob:")) offOrigin.push(u); });
  if (csp) {
    await page.route("**/*", async (route) => {
      if (route.request().resourceType() !== "document") return route.fallback();
      const response = await route.fetch();
      await route.fulfill({ response, headers: { ...response.headers(), "content-security-policy": csp } });
    });
  }
  if (csp) await page.routeWebSocket(/\/terminal/, (ws) => { ws.send(Buffer.from("demo$ ")); ws.onMessage((m) => { if (typeof m !== "string") ws.send(m); }); });
  const t0 = Date.now();
  let ready = null;
  page.on("response", (r) => { if (ready === null && r.url().startsWith(ORIGIN)) bodies.push(new URL(r.url()).pathname); });
  await page.goto(ORIGIN + "/vscode.html");
  try {
    await page.waitForSelector('html[data-workbench="ready"]', { timeout: 60000 });
    ready = Date.now() - t0;
  } catch { ready = -1; }
  if (csp) {
    const key = process.platform === "darwin" ? "Meta" : "Control";
    const palette = async (text) => { await page.keyboard.press(`${key}+Shift+P`); await page.keyboard.type(text); await page.waitForTimeout(500); await page.keyboard.press("Enter"); await page.waitForTimeout(1200); };
    // A source file (TextMate grammar and its WebAssembly tokenizer), a search, settings, the agent view,
    // the report editor, and the terminal (an echo socket stands in for the server).
    const open = async (text, folder = false) => { const row = page.locator(".explorer-folders-view .monaco-list-row").filter({ has: page.getByText(text, { exact: true }) }).first(); if (folder) await row.click(); else await row.dblclick(); await page.waitForTimeout(2500); };
    await open("README.md");
    await open("backend", true); await open("app", true); await open("auth.py");
    await open("architecture.codespy-report");
    await page.keyboard.press(`${key}+Shift+F`); await page.keyboard.type("ttl"); await page.keyboard.press("Enter"); await page.waitForTimeout(2000);
    await page.keyboard.press(`${key}+,`); await page.waitForTimeout(2500);
    await palette("Toggle Secondary Side Bar Visibility"); await page.waitForTimeout(1500);
    await palette("Terminal: Create New Terminal"); await page.keyboard.press("Enter"); await page.waitForTimeout(2500);
    await palette("Markdown: Open Preview"); await page.waitForTimeout(2000);
  }
  const inPage = await page.evaluate(() => ({ workbenchMs: window.__workbenchReadyMs, csp: window.__csp }));
  await page.waitForTimeout(1500);
  // Sizes come from the built files (the preview server does not compress); gzip level 6 and
  // brotli level 5 stand for what a CDN sends.
  const sizes = [...new Set(bodies)].map((path) => {
    const file = "dist-vscode" + path;
    if (!existsSync(file) || path.endsWith("/")) return { raw: 0, gz: 0, br: 0 };
    const b = readFileSync(file);
    return { raw: b.length, gz: gzipSync(b, { level: 6 }).length, br: brotliCompressSync(b, { params: { [constants.BROTLI_PARAM_QUALITY]: 5 } }).length, br11: process.env.BR11 ? brotliCompressSync(b).length : 0, path };
  });
  const sum = (k) => sizes.reduce((n, b) => n + b[k], 0);
  const result = { ready, workbenchMs: Math.round(inPage.workbenchMs ?? -1), requests: sizes.length, rawMB: +(sum("raw") / 1e6).toFixed(2), gzipMB: +(sum("gz") / 1e6).toFixed(2), brotliMB: +(sum("br") / 1e6).toFixed(2), brotli11MB: +(sum("br11") / 1e6).toFixed(2), top: sizes.sort((a, b) => b.raw - a.raw).slice(0, 6).map((x) => `${(x.raw / 1e6).toFixed(2)}MB ${x.path}`), violations: [...new Set([...violations, ...inPage.csp])], offOrigin: [...new Set(offOrigin)] };
  await context.close();
  return result;
}

if (mode === "perf") {
  for (let i = 0; i < 3; i++) console.log(JSON.stringify(await run({ csp: null })));
} else {
  console.log(JSON.stringify(await run({ csp: BASE_POLICY }), null, 2));
}
await browser.close();
