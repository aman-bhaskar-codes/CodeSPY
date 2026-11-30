// VSC-13 storage scrub with a real session: open files, edit, search, drive the agent through its whole script (message, patch review,
// approval, tests), reload, then read every localStorage key, sessionStorage key, Cache Storage entry and IndexedDB record and
// look for source text, queries, prompts and agent output. Run against the local API (scripts/agent_local.py) and the workbench
// dev server on port 5173:  REPOSITORY=... SNAPSHOT=... node tests/vscode/storage-session.mjs
import { chromium } from "@playwright/test";

const ORIGIN = process.env.ORIGIN ?? "http://127.0.0.1:5173";
const REPOSITORY = process.env.REPOSITORY;
const SNAPSHOT = process.env.SNAPSHOT;
if (!REPOSITORY || !SNAPSHOT) throw new Error("set REPOSITORY and SNAPSHOT");

const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
const page = await context.newPage();

// a signed-in session and an agent session on the demo snapshot
const session = await (await context.request.get(`${ORIGIN}/api/v1/session`)).json();
const created = await context.request.post(`${ORIGIN}/api/v1/agent-sessions`, {
  headers: { Origin: ORIGIN, "X-CSRF-Token": session.csrf_token, "Idempotency-Key": crypto.randomUUID() },
  data: { repository_id: REPOSITORY, snapshot_id: SNAPSHOT, mode: "act" },
});
const agent = await created.json();
await page.goto(`${ORIGIN}/vscode.html?session=${agent.id}&repo=${REPOSITORY}&snapshot=${SNAPSHOT}`);
await page.waitForSelector('html[data-workbench="ready"]', { timeout: 60000 });
await page.waitForTimeout(1500);

const key = process.platform === "darwin" ? "Meta" : "Control";
const rows = () => page.locator(".explorer-folders-view .monaco-list-row");
const open = async (text, folder = false) => {
  const row = rows().filter({ has: page.getByText(text, { exact: true }) }).first();
  if (folder) await row.click();
  else await row.dblclick();
  await page.waitForTimeout(1200);
};
// a file the demo agent's patch does not touch, so the typed text and the agent's change do not collide
await open("pyproject.toml");
await page.keyboard.press(`${key}+End`);
await page.keyboard.type("\n# SECRET-TYPED-TEXT-12345\n");
await page.waitForTimeout(2500); // autosave writes it to the workspace on the server
await page.keyboard.press(`${key}+Shift+F`);
await page.keyboard.type("SEARCH-QUERY-98765");
await page.keyboard.press("Enter");
await page.waitForTimeout(2000);

// the agent panel: send, review and apply, allow the test run
await page.keyboard.press(`${key}+Alt+B`);
await page.waitForTimeout(1500);
const box = page.getByPlaceholder(/Ask the agent/);
await box.click();
await box.fill("PROMPT-TEXT-55555 fix the token lifetime off by one");
await page.getByRole("button", { name: "Send" }).click();
await page.getByRole("button", { name: "Review changes" }).first().waitFor({ timeout: 30000 });
await page.getByRole("button", { name: "Review changes" }).first().click();
await page.getByRole("button", { name: /^Apply \d+ of \d+/ }).click();
await page.getByRole("button", { name: "Allow once" }).waitFor({ timeout: 30000 });
await page.getByRole("button", { name: "Allow once" }).click();
await page.getByText("All the tests pass").first().waitFor({ timeout: 30000 });
await page.waitForTimeout(1500);

await page.reload();
await page.waitForSelector('html[data-workbench="ready"]', { timeout: 60000 });
await page.waitForTimeout(3000);

// CONTROL=1 plants a needle in localStorage first: the scan must then fail, which shows it can see what it looks for.
if (process.env.CONTROL) await page.evaluate(() => localStorage.setItem("control", "SEARCH-QUERY-98765"));
const dump = await page.evaluate(async () => {
  const out = { localStorage: {}, sessionStorage: {}, cache: {}, indexedDB: {} };
  for (let i = 0; i < localStorage.length; i++) out.localStorage[localStorage.key(i)] = localStorage.getItem(localStorage.key(i));
  for (let i = 0; i < sessionStorage.length; i++) out.sessionStorage[sessionStorage.key(i)] = sessionStorage.getItem(sessionStorage.key(i));
  for (const name of await caches.keys()) {
    const cache = await caches.open(name);
    out.cache[name] = [];
    for (const req of await cache.keys()) out.cache[name].push([req.url, (await (await cache.match(req)).text()).slice(0, 200000)]);
  }
  for (const info of await indexedDB.databases()) {
    const db = await new Promise((res, rej) => { const r = indexedDB.open(info.name); r.onsuccess = () => res(r.result); r.onerror = () => rej(r.error); });
    out.indexedDB[info.name] = {};
    for (const store of [...db.objectStoreNames]) {
      const tx = db.transaction(store, "readonly");
      const objects = tx.objectStore(store);
      const [values, keys] = await Promise.all([
        new Promise((res) => { const r = objects.getAll(); r.onsuccess = () => res(r.result); }),
        new Promise((res) => { const r = objects.getAllKeys(); r.onsuccess = () => res(r.result); }),
      ]);
      out.indexedDB[info.name][store] = values.map((v, i) => [String(keys[i]), typeof v === "string" ? v : v instanceof Uint8Array || v instanceof ArrayBuffer ? new TextDecoder().decode(v) : JSON.stringify(v)]);
    }
    db.close();
  }
  return out;
});

const needles = [
  "SECRET-TYPED-TEXT-12345", "SEARCH-QUERY-98765", "PROMPT-TEXT-55555", "fix the token lifetime",
  "ttl = base - 1", "ttl = base", "def lifetime", "Token lifetimes", "is_expired",
  "All the tests pass", "3 passed", "pytest", "Review changes", "backend/tests",
];
const hits = [];
const scan = (where, k, v) => { for (const n of needles) if (v.includes(n) || k.includes(n)) hits.push(`${where}/${k.slice(0, 80)} contains ${JSON.stringify(n)}`); };
for (const [k, v] of Object.entries(dump.localStorage)) scan("localStorage", k, v);
for (const [k, v] of Object.entries(dump.sessionStorage)) scan("sessionStorage", k, v);
for (const [name, entries] of Object.entries(dump.cache)) for (const [k, v] of entries) scan(`cache:${name}`, k, v);
for (const [db, stores] of Object.entries(dump.indexedDB)) for (const [store, rowsOf] of Object.entries(stores)) for (const [k, v] of rowsOf) scan(`indexedDB:${db}/${store}`, k, v);

console.log(JSON.stringify({
  localStorageKeys: Object.keys(dump.localStorage),
  sessionStorageKeys: Object.keys(dump.sessionStorage),
  caches: Object.fromEntries(Object.entries(dump.cache).map(([n, e]) => [n, e.length])),
  indexedDB: Object.fromEntries(Object.entries(dump.indexedDB).map(([n, s]) => [n, Object.fromEntries(Object.entries(s).map(([st, r]) => [st, r.map(([k]) => k.slice(0, 60))]))])),
  hits: hits.length ? hits : "none",
}, null, 2));
await browser.close();
process.exit(hits.length ? 1 : 0);
