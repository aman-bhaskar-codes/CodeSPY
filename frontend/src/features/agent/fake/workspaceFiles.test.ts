import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import Ajv2020 from "ajv/dist/2020";
import { describe, expect, it } from "vitest";
import { CodingScenario } from "./codingScenario";
import { sha256, WorkspaceError, WorkspaceFiles } from "./workspaceFiles";

const here = dirname(fileURLToPath(import.meta.url));
const schema = JSON.parse(
  readFileSync(
    resolve(here, "../../../../../docs/contracts/AgentEventV1.schema.json"),
    "utf8",
  ),
);
const ajv = new Ajv2020({ strict: false, allErrors: true });
ajv.addKeyword("discriminator");
const envelope = ajv.compile({ ...schema.envelope, $defs: schema.$defs });
const payloads = new Map(
  Object.entries(schema.payloads).map(([type, body]) => [
    type,
    ajv.compile({ ...(body as object), $defs: schema.$defs }),
  ]),
);
const valid = (s: CodingScenario) =>
  s.agent.delivered.forEach((event) => {
    expect(envelope(event), JSON.stringify(envelope.errors)).toBe(true);
    const check = payloads.get(event.type)!;
    expect(
      check(event.payload),
      `${event.type} ${JSON.stringify(check.errors)}`,
    ).toBe(true);
  });

const AUTH = "backend/app/auth.py";
const fails = (fn: () => unknown, status: number, code: string) => {
  try {
    fn();
  } catch (error) {
    expect(error).toBeInstanceOf(WorkspaceError);
    expect(error).toMatchObject({ status, code });
    return (error as WorkspaceError).body;
  }
  throw new Error("expected a WorkspaceError");
};
const scenario = () => {
  const s = new CodingScenario("10000000-0000-4000-8000-0000000000b1");
  s.agent.run();
  return s;
};
const types = (s: CodingScenario) => s.agent.delivered.map((e) => e.type);

describe("WorkspaceFiles", () => {
  it("starts with the four demo files at revision 0", () => {
    const w = new WorkspaceFiles();
    expect(w.paths()).toHaveLength(4);
    const file = w.read(AUTH);
    expect(file.revision).toBe(0);
    expect(file.sha256).toBe(sha256(file.content));
    expect(file.size).toBe(Buffer.byteLength(file.content));
    expect(file.content).toContain("if now > exp:");
  });

  it("creates, updates, and no-ops on identical content", () => {
    const w = new WorkspaceFiles();
    const created = w.save("notes.txt", "hi", null);
    expect(created).toMatchObject({ revision: 1, changed: true });
    const updated = w.save("notes.txt", "hello", created.sha256);
    expect(updated.revision).toBe(2);
    const same = w.save("notes.txt", "hello", updated.sha256);
    expect(same).toMatchObject({ revision: 2, changed: false });
    expect(w.read("notes.txt").content).toBe("hello");
  });

  it("conflicts on a stale hash, create over existing, and a hash for a missing file", () => {
    const w = new WorkspaceFiles();
    const body = fails(
      () => w.save(AUTH, "x", "0".repeat(64)),
      409,
      "workspace_conflict",
    );
    expect(body).toMatchObject({
      path: AUTH,
      expected_hash: "0".repeat(64),
      author_of_actual: "user",
    });
    fails(() => w.save(AUTH, "x", null), 409, "workspace_conflict");
    fails(
      () => w.save("nope.txt", "x", "0".repeat(64)),
      409,
      "workspace_conflict",
    );
  });

  it("rejects missing, sensitive, oversize and malformed paths", () => {
    const w = new WorkspaceFiles();
    fails(() => w.read("nope.txt"), 404, "file_not_found");
    for (const p of [".env", "a/.env.local", "k.pem", "a/b.key"])
      fails(() => w.read(p), 403, "sensitive_path");
    for (const p of ["", "/etc/passwd", "a/../b", "a\\b"])
      fails(() => w.read(p), 422, "path_rejected");
    fails(
      () => w.save("big.txt", "x".repeat(1024 * 1024 + 1), null),
      413,
      "file_too_large",
    );
    fails(() => w.save(".env", "x", null), 403, "sensitive_path");
    fails(() => w.save("../x", "x", null), 422, "path_rejected");
    expect(w.save("max.txt", "x".repeat(1024 * 1024), null).changed).toBe(true);
  });

  it("reports the last author of the file in a conflict", () => {
    const w = new WorkspaceFiles();
    const stale = w.read(AUTH).sha256;
    w.agentWrite(AUTH, "agent text\n");
    expect(
      fails(() => w.save(AUTH, "mine", stale), 409, "workspace_conflict"),
    ).toMatchObject({
      author_of_actual: "agent",
    });
    const fresh = w.read(AUTH).sha256;
    w.save(AUTH, "user text\n", fresh);
    expect(
      fails(() => w.save(AUTH, "mine", fresh), 409, "workspace_conflict"),
    ).toMatchObject({
      author_of_actual: "user",
    });
  });
});

describe("workspace files in a scenario", () => {
  it("emits a user revision on save, none on a no-op, and keeps the counter shared", () => {
    const s = scenario();
    const file = s.readFile(AUTH);
    const saved = s.saveFile(AUTH, file.content + "# edit\n", file.sha256);
    expect(saved.revision).toBe(1);
    s.saveFile(AUTH, file.content + "# edit\n", saved.sha256);
    s.agent.run();
    const revisions = s.agent.delivered.filter(
      (e) => e.type === "workspace.revision",
    );
    expect(revisions).toHaveLength(1);
    expect(revisions[0]!.payload).toMatchObject({
      revision: 1,
      author: "user",
      changed_paths: [AUTH],
    });
    valid(s);
  });

  it("enqueues one conflict for repeated identical stale saves", () => {
    const s = scenario();
    const stale = s.readFile(AUTH).sha256;
    s.agentEdit(AUTH, "changed by the agent\n");
    for (let i = 0; i < 3; i++)
      expect(() => s.saveFile(AUTH, "mine", stale)).toThrow(WorkspaceError);
    s.agent.run();
    const conflicts = s.agent.delivered.filter(
      (e) => e.type === "workspace.conflict",
    );
    expect(conflicts).toHaveLength(1);
    expect(conflicts[0]!.payload).toMatchObject({
      path: AUTH,
      expected_hash: stale,
      actual_hash: sha256("changed by the agent\n"),
      author_of_actual: "agent",
    });
    valid(s);
  });

  it("emits conflicts that validate for create-over-existing and a missing file", () => {
    const s = scenario();
    expect(() => s.saveFile(AUTH, "x", null)).toThrow(WorkspaceError);
    expect(() => s.saveFile("gone.txt", "x", "a".repeat(64))).toThrow(
      WorkspaceError,
    );
    s.agent.run();
    expect(types(s).filter((t) => t === "workspace.conflict")).toHaveLength(2);
    valid(s);
  });

  it("agent edit enqueues an agent revision and a following fresh save succeeds", () => {
    const s = scenario();
    const { sha256: hash, revision } = s.agentEdit("pyproject.toml", "agent\n");
    expect(revision).toBe(1);
    s.agent.run();
    expect(s.agent.delivered.at(-1)!.payload).toMatchObject({
      revision: 1,
      author: "agent",
    });
    expect(s.saveFile("pyproject.toml", "user\n", hash).revision).toBe(2);
    s.agent.run();
    valid(s);
  });

  it("allows saves while the scenario waits for approval", () => {
    const s = scenario();
    s.sendMessage("fix it", "k1");
    s.agent.run();
    const file = s.readFile("pyproject.toml");
    expect(() =>
      s.saveFile("pyproject.toml", "x\n", file.sha256),
    ).not.toThrow();
    s.agent.run();
    valid(s);
  });
});
