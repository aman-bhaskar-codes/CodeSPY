"use strict";
// Build entry for the sandboxed React starter. Reads one JSON object on stdin ({files:[{path,b64}]}),
// writes only allowlisted paths into a scratch folder next to the starter's fixed config, runs typecheck,
// tests and the production build with no network, and prints one JSON object on stdout.
const fs = require("node:fs");
const path = require("node:path");
const { spawnSync } = require("node:child_process");

const WORK = "/work";
const STARTER = "/starter";
const MAX_FILES = 200;
const MAX_FILE = 512 * 1024;
const MAX_DIST_FILES = 60;
const MAX_DIST_BYTES = 4 * 1024 * 1024;
const ALLOWED = /^(?:index\.html|src\/[A-Za-z0-9_.\/-]{1,190}\.(?:tsx?|jsx?|css|json|svg))$/;
const FIXED = new Set(["src/setup.ts"]); // supplied by the starter, never by the project

function tail(text, size) { return text.length > size ? "…" + text.slice(-size) : text; }
function clean(text) { return text.replace(/\x1b\[[0-9;]*m/g, ""); }

function step(name, args, seconds) {
  const done = spawnSync("npx", ["--no-install", ...args], {
    cwd: WORK, encoding: "utf8", timeout: seconds * 1000, maxBuffer: 4 * 1024 * 1024,
    env: { ...process.env, CI: "1", NO_COLOR: "1" },
  });
  const log = clean((done.stdout || "") + (done.stderr || ""));
  return { name, ok: done.status === 0 && !done.error, log: tail(log, 3000), raw: log };
}

function walk(dir, base = dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(dir, entry.name);
    return entry.isDirectory() ? walk(full, base) : [path.relative(base, full)];
  });
}

function main() {
  const input = JSON.parse(fs.readFileSync(0, "utf8"));
  const files = Array.isArray(input.files) ? input.files : [];
  if (files.length > MAX_FILES) throw new Error("too many files");
  const given = new Set();
  for (const file of files) {
    const rel = String(file.path);
    if (!ALLOWED.test(rel) || rel.split("/").includes("..") || FIXED.has(rel)) continue;
    const data = Buffer.from(String(file.b64), "base64");
    if (data.length > MAX_FILE) throw new Error("file too large");
    fs.mkdirSync(path.dirname(path.join(WORK, rel)), { recursive: true });
    fs.writeFileSync(path.join(WORK, rel), data);
    given.add(rel);
  }
  // Fixed config comes from the image; the page shell and entry fall back to the starter's.
  for (const rel of ["package.json", "tsconfig.json", "vite.config.ts", "src/setup.ts"]) {
    fs.mkdirSync(path.dirname(path.join(WORK, rel)), { recursive: true });
    fs.copyFileSync(path.join(STARTER, rel), path.join(WORK, rel));
  }
  for (const rel of ["index.html", "src/main.tsx"]) {
    if (!given.has(rel)) {
      fs.mkdirSync(path.dirname(path.join(WORK, rel)), { recursive: true });
      fs.copyFileSync(path.join(STARTER, rel), path.join(WORK, rel));
    }
  }
  fs.mkdirSync(path.join(WORK, "node_modules"), { recursive: true });
  for (const entry of fs.readdirSync(path.join(STARTER, "node_modules"))) {
    fs.symlinkSync(path.join(STARTER, "node_modules", entry), path.join(WORK, "node_modules", entry));
  }

  const steps = [];
  let tests = null;
  const results = [
    () => step("typecheck", ["tsc", "--noEmit"], 90),
    () => {
      const run = step("test", ["vitest", "run", "--reporter=json", "--outputFile=/tmp/vitest.json", "--passWithNoTests"], 90);
      try {
        const report = JSON.parse(fs.readFileSync("/tmp/vitest.json", "utf8"));
        tests = { passed: report.numPassedTests | 0, failed: report.numFailedTests | 0 };
        const failures = (report.testResults || []).flatMap((file) =>
          (file.assertionResults || []).filter((t) => t.status === "failed")
            .map((t) => `${t.fullName}: ${String((t.failureMessages || [""])[0]).split("\n")[0]}`));
        if (failures.length) run.log = tail(failures.join("\n"), 3000);
        else if (run.ok) run.log = `${tests.passed} test(s) passed`;
      } catch { /* the log from the runner itself stands */ }
      return run;
    },
    () => step("build", ["vite", "build"], 90),
  ];
  for (const go of results) {
    const done = go();
    steps.push({ name: done.name, ok: done.ok, log: done.log });
    if (!done.ok) return { steps, tests, dist: [] };
  }
  const root = path.join(WORK, "dist");
  const names = walk(root);
  let bytes = 0;
  const dist = names.slice(0, MAX_DIST_FILES).map((rel) => {
    const data = fs.readFileSync(path.join(root, rel));
    bytes += data.length;
    return { path: rel.split(path.sep).join("/"), b64: data.toString("base64") };
  });
  if (names.length > MAX_DIST_FILES || bytes > MAX_DIST_BYTES) {
    steps.push({ name: "output", ok: false, log: "The production output is too large to copy back." });
    return { steps, tests, dist: [] };
  }
  return { steps, tests, dist };
}

try {
  process.stdout.write(JSON.stringify(main()) + "\n");
} catch (error) {
  process.stdout.write(JSON.stringify({ steps: [{ name: "input", ok: false, log: String(error.message).slice(0, 200) }], tests: null, dist: [] }) + "\n");
}
