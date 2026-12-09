// Records the project walk-through: node scripts/demo.mjs <repository> <snapshot> [outDir]
// Needs the demo stack (scripts/demo_stack.sh) running. Writes a .webm of the whole run and a few screenshots.
import { chromium } from "@playwright/test";
import { mkdirSync } from "node:fs";

const [repo, snap, out = "../work/demo-video"] = process.argv.slice(2);
const base = "http://127.0.0.1:5173";
mkdirSync(out, { recursive: true });
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({
  viewport: { width: 1280, height: 800 },
  recordVideo: { dir: out, size: { width: 1280, height: 800 } },
});
const page = await context.newPage();
const sess = await (await context.request.get(`${base}/api/v1/session`)).json();
const created = await context.request.post(`${base}/api/v1/agent-sessions`, {
  headers: { Origin: base, "X-CSRF-Token": sess.csrf_token, "Idempotency-Key": crypto.randomUUID() },
  data: { repository_id: repo, snapshot_id: snap, mode: "act" },
});
const agent = await created.json();
const caption = (text) =>
  page.evaluate((t) => {
    let el = document.getElementById("demo-caption");
    if (!el) {
      el = document.createElement("div");
      el.id = "demo-caption";
      el.style.cssText =
        "position:fixed;left:50%;bottom:34px;transform:translateX(-50%);z-index:99999;background:#0b1220ee;color:#e7edf5;border:1px solid #3b82f6;border-radius:10px;padding:10px 18px;font:600 17px system-ui;max-width:900px;text-align:center;pointer-events:none";
      document.body.appendChild(el);
    }
    el.textContent = t;
  }, text);
const shot = (n) => page.screenshot({ path: `${out}/${n}.png` });
const pause = (ms) => page.waitForTimeout(ms);

await page.goto(`${base}/vscode.html?session=${agent.id}&repo=${repo}&snapshot=${snap}`);
await page.waitForSelector('html[data-workbench="ready"]', { timeout: 90000 });
await pause(1500);
await caption("CodeSPY: an AI engineer working inside a VS Code-style IDE in the browser");
await pause(2500);
await caption("Real editor, explorer, search, source control, terminal and extensions");
await pause(2000);
// open the agent
await page.locator('a[aria-label^="Toggle Secondary Side Bar"]').click();
const composer = page.getByPlaceholder(/Ask the agent/);
await composer.waitFor({ timeout: 20000 });
await shot("1-ready");
await caption("Ask the agent to build a Flask calculator: Python, Flask, HTML and CSS");
await composer.click();
const prompt = "Build a calculator web app in a new folder called calculator: calculator/__init__.py, calculator/logic.py with add, subtract, multiply and divide (divide by zero raises ValueError), calculator/app.py a Flask app with a / route and a POST /calculate JSON route that uses logic.py, calculator/templates/index.html with a calculator keypad and display, calculator/static/style.css with a clean dark style, and calculator/test_logic.py with pytest tests for logic.py. Then run the code with run_command: first python -m pytest calculator/test_logic.py -q, then a python -c one-liner that imports calculator.logic and prints 12*7 and 10/4, then if flask is installed a python -c that uses calculator.app.app.test_client() to POST /calculate with JSON {\"a\": 12, \"b\": 7, \"operation\": \"multiply\"} and prints the JSON response. Show me the output of each.";
for (let i = 0; i < 60 && !(await composer.isEnabled()); i++) await pause(1000);
await composer.click();
await composer.fill(prompt);
await pause(1200);
await page.getByRole("button", { name: "Send" }).click();
await caption("Gemini plans the files and writes them. You review every change");
let idle = 0, steps = 0;
const t0 = Date.now();
while (Date.now() - t0 < 240000 && idle < 8) {
  const allow = page.getByRole("button", { name: "Allow once" });
  const apply = page.getByRole("button", { name: /^Apply \d+ of \d+/ });
  const review = page.getByRole("button", { name: "Review changes" }).first();
  if (await allow.isVisible().catch(() => false)) {
    await caption("The agent asks before running a command");
    await pause(1200);
    await allow.first().click({ timeout: 5000, force: true }).catch(() => {}); steps++; idle = 0;
  } else if (await apply.isVisible().catch(() => false)) {
    await caption("Each change is shown as a diff before it is applied");
    await pause(1800);
    await apply.first().click({ timeout: 5000 }).catch(() => {}); steps++; idle = 0;
  } else if (await review.isVisible().catch(() => false)) {
    await review.click({ timeout: 5000 }).catch(() => {}); idle = 0; await pause(1200);
  } else idle++;
  await pause(1200);
}
console.log("steps", steps);
await shot("a-done");
await caption("The agent ran the code: tests and live output in the terminal");
await pause(5000);
await caption("Files created by the agent appear in the explorer");
await page.getByRole("tab", { name: /Explorer/ }).click();
await pause(2500);
for (const f of ["app.py", "index.html", "style.css"]) {
  await page.keyboard.press("Meta+P");
  await page.keyboard.type(f);
  await pause(900);
  await page.keyboard.press("Enter");
  await caption("calculator/" + f + ", written by the agent");
  await pause(3200);
  await shot("f-" + f);
}
await caption("Python + Flask backend, HTML page, CSS styling, pytest tests: all by the agent");
await pause(3500);
await context.close();
await browser.close();
console.log("done");
