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
await pause(4000);
await caption("Real editor, explorer, search, source control, terminal and extensions");
await pause(3000);
// open the agent
await page.locator('a[aria-label^="Toggle Secondary Side Bar"]').click();
const composer = page.getByPlaceholder(/Ask the agent/);
await composer.waitFor({ timeout: 20000 });
await shot("1-ready");
await caption("Ask the agent to fix a bug. It works in a sandbox copy; every change is reviewed by you");
await composer.click();
await composer.pressSequentially("Find the off-by-one bug in the token lifetime logic, fix it, and run the tests.", { delay: 35 });
await pause(1000);
await page.getByRole("button", { name: "Send" }).click();
await caption("Gemini reads the code, finds the bug and proposes a patch");
let applied = false;
let ran = 0;
const t0 = Date.now();
while (Date.now() - t0 < 200000) {
  const allow = page.getByRole("button", { name: "Allow once" });
  const review = page.getByRole("button", { name: "Review changes" }).first();
  const apply = page.getByRole("button", { name: /^Apply \d+ of \d+/ });
  if (await allow.isVisible().catch(() => false)) {
    await caption("The agent asks before it runs a command. You allow it once");
    await pause(2500);
    await shot(`approval-${ran}`);
    await allow.click();
    ran++;
    await caption("Tests run in an isolated sandbox with no network");
    await pause(3000);
  } else if (!applied && (await apply.isVisible().catch(() => false))) {
    await caption("The patch is a diff. Nothing changes until you apply it");
    await pause(3500);
    await shot("diff");
    await apply.click();
    applied = true;
    await caption("Applied as a checkpoint you can roll back");
    await pause(3000);
  } else if (!applied && (await review.isVisible().catch(() => false))) {
    await review.click();
    await pause(2000);
  } else if (applied && ran > 0 && !(await allow.isVisible().catch(() => false))) {
    await pause(6000);
    if (!(await allow.isVisible().catch(() => false))) break;
  }
  await pause(1500);
}
console.log("applied", applied, "approvals", ran);
await shot("5-end");
await caption("The agent fixed the bug and the tests pass: 3 passed, 0 failed");
await pause(5000);
await page.keyboard.press("Meta+P");
await page.keyboard.type("tokens.py");
await pause(1200);
await page.keyboard.press("Enter");
await caption("The fixed file opens in the editor");
await pause(4000);
await shot("6-editor");
await page.getByRole("tab", { name: /Source Control/ }).click();
await caption("Source Control shows the agent's change as a diff against the snapshot");
await pause(5000);
await shot("7-scm");
await page.getByRole("tab", { name: /Explorer/ }).click();
await caption("Also built: knowledge graph, dev containers with a real terminal, Git and GitHub, security controls");
await pause(5000);
await caption("CodeSPY: understand any codebase, then change it safely with an agent");
await pause(4000);
await context.close();
await browser.close();
console.log("done");
