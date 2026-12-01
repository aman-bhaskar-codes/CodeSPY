// VSC-0 storage scrub: after a session of opening files, searching, typing in a file, and the agent view,
// read every localStorage key and every IndexedDB record and look for source text and queries.
import { chromium } from "@playwright/test";
const URL_ = process.env.URL ?? "http://127.0.0.1:5201/vscode.html";
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
const page = await context.newPage();
await page.goto(URL_);
await page.waitForSelector('html[data-workbench="ready"]');
await page.waitForTimeout(1500);
const key = "Meta";
const open = async (text, folder = false) => { const row = page.locator(".explorer-folders-view .monaco-list-row").filter({ has: page.getByText(text, { exact: true }) }).first(); if (folder) await row.click(); else await row.dblclick(); await page.waitForTimeout(1500); };
await open("backend", true); await open("app", true); await open("tokens.py");
await page.keyboard.press(`${key}+End`); await page.keyboard.type("\n# SECRET-TYPED-TEXT-12345\n"); await page.waitForTimeout(800);
await page.keyboard.press(`${key}+Shift+F`); await page.keyboard.type("SEARCH-QUERY-98765"); await page.keyboard.press("Enter"); await page.waitForTimeout(1500);
await page.keyboard.press(`${key}+Shift+P`); await page.keyboard.type("Toggle Secondary Side Bar Visibility"); await page.waitForTimeout(400); await page.keyboard.press("Enter"); await page.waitForTimeout(1500);
await page.reload();
await page.waitForSelector('html[data-workbench="ready"]');
await page.waitForTimeout(2500);
const dump = await page.evaluate(async () => {
  const out = { localStorage: {}, indexedDB: {} };
  for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i); out.localStorage[k] = localStorage.getItem(k); }
  const dbs = await indexedDB.databases();
  for (const info of dbs) {
    const db = await new Promise((res, rej) => { const r = indexedDB.open(info.name); r.onsuccess = () => res(r.result); r.onerror = () => rej(r.error); });
    out.indexedDB[info.name] = {};
    for (const store of [...db.objectStoreNames]) {
      const tx = db.transaction(store, "readonly");
      const all = await new Promise((res) => { const r = tx.objectStore(store).getAll(); const keys = tx.objectStore(store).getAllKeys(); r.onsuccess = () => keys.onsuccess = () => res(r.result.map((v, i) => [String(keys.result[i]), typeof v === "string" ? v : v instanceof Uint8Array || v instanceof ArrayBuffer ? new TextDecoder().decode(v) : JSON.stringify(v)])); });
      out.indexedDB[info.name][store] = all;
    }
    db.close();
  }
  return out;
});
const text = JSON.stringify(dump);
const needles = ["SECRET-TYPED-TEXT-12345", "SEARCH-QUERY-98765", "ttl = base - 1", "Token lifetimes", "is_expired", "Demo repository"];
const found = Object.fromEntries(needles.map((n) => [n, text.includes(n)]));
const sizes = { localStorageKeys: Object.keys(dump.localStorage).length, indexedDBs: Object.fromEntries(Object.entries(dump.indexedDB).map(([n, s]) => [n, Object.fromEntries(Object.entries(s).map(([st, rows]) => [st, rows.length]))])) };
console.log(JSON.stringify({ found, sizes, localStorageKeys: Object.keys(dump.localStorage).slice(0, 40) }, null, 2));
const hits = [];
for (const [db, stores] of Object.entries(dump.indexedDB)) for (const [store, rows] of Object.entries(stores)) for (const [k, v] of rows) for (const n of needles) if (v.includes(n) || k.includes(n)) hits.push(`${db}/${store}/${k.slice(0, 80)} contains ${n}`);
for (const [k, v] of Object.entries(dump.localStorage)) for (const n of needles) if (v.includes(n) || k.includes(n)) hits.push(`localStorage/${k.slice(0, 80)} contains ${n}`);
console.log("HITS:", hits.length ? hits : "none");
await browser.close();
