// VSC-0 accessibility comparison: axe on the current React shell (fixture server, port 5192) and on the new
// workbench (production build, port 5201), same rules, comparable states: file explorer, a source file open,
// the agent panel and the Problems/Terminal-free default layout.
import AxeBuilder from "@axe-core/playwright";
import { chromium } from "@playwright/test";

const TAGS = ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"];
const R = "11111111-1111-4111-8111-111111111111";
const S = "22222222-2222-4222-8222-222222222222";
const browser = await chromium.launch({ channel: "chrome", headless: true });

async function analyse(page, label) {
  const result = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  const rows = result.violations.map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.length, sample: v.nodes[0]?.target?.join(" ").slice(0, 100) }));
  return { label, violations: rows };
}

async function oldShell() {
  const page = await (await browser.newContext({ viewport: { width: 1280, height: 800 } })).newPage();
  await page.route("**/api/v1/**", (route) => {
    const url = new URL(route.request().url());
    const json = (body) => route.fulfill({ contentType: "application/json", body: JSON.stringify(body) });
    if (url.pathname.endsWith("/session")) return json({ principal_id: "x", csrf_token: "x", auth_backend: "local_fixture", schema_version: 1 });
    if (url.pathname.endsWith("/repositories")) return json({ items: [{ id: R, display_name: "demo", latest_snapshot_id: S }], next_cursor: null });
    if (url.pathname.endsWith("/inventory")) return json({ items: [{ id: "f1", path: "app/auth.py", eligible: true, exclusion_reason: null, language: "python", size_bytes: 1, sha256: "a".repeat(64) }], next_cursor: null });
    if (url.pathname.endsWith("/source-view")) return json({ content_text: "import os\ndef login():\n    return 1\n", representation: "model_safe", policy_version: "v1", content_sha256: "b".repeat(64), is_omitted: false });
    return json({ items: [], next_cursor: null });
  });
  const out = [];
  await page.goto(`http://127.0.0.1:5192/?repository=${R}&snapshot=${S}`);
  await page.getByRole("tree", { name: "Files" }).waitFor();
  out.push(await analyse(page, "old shell: explorer"));
  await page.getByRole("main").focus();
  await page.keyboard.press("Control+P");
  await page.getByRole("combobox", { name: "Go to file" }).fill("auth");
  await page.keyboard.press("Enter");
  await page.getByRole("region", { name: /Source of/ }).waitFor();
  await page.waitForTimeout(1500);
  out.push(await analyse(page, "old shell: file open"));
  await page.close();
  return out;
}

async function newShell() {
  const page = await (await browser.newContext({ viewport: { width: 1280, height: 800 } })).newPage();
  await page.routeWebSocket(/\/terminal/, (ws) => ws.send(Buffer.from("demo$ ")));
  await page.goto("http://127.0.0.1:5201/vscode.html");
  await page.waitForSelector('html[data-workbench="ready"]');
  await page.waitForTimeout(1500);
  const key = "Meta";
  const out = [];
  out.push(await analyse(page, "workbench: explorer"));
  const open = async (text, folder = false) => { const row = page.locator(".explorer-folders-view .monaco-list-row").filter({ has: page.getByText(text, { exact: true }) }).first(); if (folder) await row.click(); else await row.dblclick(); await page.waitForTimeout(2000); };
  await open("backend", true); await open("app", true); await open("auth.py");
  await page.waitForTimeout(1500);
  out.push(await analyse(page, "workbench: file open"));
  await page.keyboard.press(`${key}+Shift+P`); await page.keyboard.type("Toggle Secondary Side Bar Visibility"); await page.waitForTimeout(500); await page.keyboard.press("Enter");
  await page.waitForTimeout(2000);
  out.push(await analyse(page, "workbench: agent view open"));
  await page.close();
  return out;
}

const all = [...(await oldShell()), ...(await newShell())];
for (const r of all) {
  console.log(`\n== ${r.label}: ${r.violations.length} rules`);
  for (const v of r.violations) console.log(`  ${v.impact?.padEnd(8)} ${v.id} (${v.nodes}) ${v.sample}`);
}
await browser.close();
