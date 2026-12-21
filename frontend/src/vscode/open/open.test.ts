// @vitest-environment node
import { inflateRawSync } from "node:zlib";
import { describe, expect, it } from "vitest";
import {
  fromFileList,
  select,
  skippedByName,
  FolderTooLargeError,
  MAX_ENTRIES,
  type PickedFile,
} from "./folder";
import {
  cloneRepository,
  createBlankProject,
  openLocalFolder,
  OpenFolderError,
  workbenchUrl,
  type IntakeApi,
} from "./openFolder";

const file = (path: string, text = "x"): PickedFile => ({
  path,
  size: text.length,
  read: async () => new TextEncoder().encode(text),
});

describe("choosing what to upload", () => {
  it("drops git, dependency and cache directories and OS files, and says what it dropped", () => {
    const picked = select("demo", [
      file("src/app.py"),
      file(".git/config"),
      file("node_modules/x/index.js"),
      file("pkg/__pycache__/a.pyc"),
      file(".DS_Store"),
      file("README.md"),
    ]);
    expect(picked.files.map((f) => f.path)).toEqual([
      "src/app.py",
      "README.md",
    ]);
    expect(picked.skipped.map((s) => s.path)).toEqual([
      ".git/config",
      "node_modules/x/index.js",
      "pkg/__pycache__/a.pyc",
      ".DS_Store",
    ]);
    expect(skippedByName("a/node_modules/b.js")).toBe(true);
    expect(skippedByName("node_modules_notes.md")).toBe(false);
  });

  it("skips a file over 8 MiB but fails clearly when the folder is over the upload limits", () => {
    const big: PickedFile = {
      path: "big.bin",
      size: 9 * 1024 * 1024,
      read: async () => new Uint8Array(),
    };
    expect(select("d", [big, file("a.txt")]).skipped).toEqual([
      { path: "big.bin", reason: "too_large" },
    ]);
    const many = Array.from({ length: MAX_ENTRIES + 1 }, (_, i) =>
      file(`f${i}.txt`),
    );
    expect(() => select("d", many)).toThrow(FolderTooLargeError);
    const heavy = Array.from({ length: 14 }, (_, i): PickedFile => ({
      path: `h${i}.bin`,
      size: 8 * 1024 * 1024,
      read: async () => new Uint8Array(),
    }));
    expect(() => select("d", heavy)).toThrow(/larger than one upload/);
  });

  it("reads a folder input's list, using the folder name and relative paths", () => {
    const make = (rel: string) =>
      Object.assign(new File(["x"], rel.split("/").pop()!), {
        webkitRelativePath: rel,
      });
    const picked = fromFileList([
      make("proj/src/a.py"),
      make("proj/README.md"),
    ]);
    expect(picked.name).toBe("proj");
    expect(picked.files.map((f) => f.path)).toEqual(["src/a.py", "README.md"]);
  });
});

function fakeApi(
  states: string[],
  log: string[] = [],
): IntakeApi & { log: string[] } {
  let polls = 0;
  return {
    log,
    async createRepository(name) {
      log.push(`repo:${name}`);
      return { id: "r1" };
    },
    async reserveUpload(repo, filename, size) {
      log.push(`reserve:${repo}:${filename}:${size > 0}`);
      return { id: "s1" };
    },
    async putContent(id, zip) {
      log.push(`put:${id}:${zip.size > 0}`);
    },
    async submission() {
      const state = states[Math.min(polls++, states.length - 1)];
      return {
        state,
        snapshot_id: state === "admitted" ? "snap1" : null,
        error_code: state === "rejected" ? "unsafe_path" : null,
      };
    },
    async cancelSubmission(id) {
      log.push(`cancel:${id}`);
    },
    async createSession(repo, snap) {
      log.push(`session:${repo}:${snap}`);
      return { id: "sess1" };
    },
  };
}
const progress = (signal = new AbortController().signal) => ({
  report: () => {},
  signal,
});
const fast = { pollMs: 0, sleep: async () => {} };

it("admits a blank project starter before creating its session", async () => {
  const api = fakeApi(["admission_queued", "admitted"]);
  const putContent = api.putContent;
  api.putContent = async (id, archive, signal) => {
    const bytes = new Uint8Array(await archive.arrayBuffer());
    const header = new DataView(bytes.buffer);
    const nameEnd = 30 + header.getUint16(26, true);
    expect(new TextDecoder().decode(bytes.slice(30, nameEnd))).toBe(
      "README.md",
    );
    const start = nameEnd + header.getUint16(28, true);
    const compressed = bytes.slice(start, start + header.getUint32(18, true));
    const html =
      header.getUint16(8, true) === 8 ? inflateRawSync(compressed) : compressed;
    expect(new TextDecoder().decode(html)).toContain("# New project");
    await putContent(id, archive, signal);
  };

  expect(await createBlankProject("First App", api, progress(), fast)).toEqual({
    repositoryId: "r1",
    snapshotId: "snap1",
    sessionId: "sess1",
  });
  expect(api.log).toEqual([
    "repo:First App",
    "reserve:r1:First App.zip:true",
    "put:s1:true",
    "session:r1:snap1",
  ]);
});

describe("open a local folder", () => {
  const selection = select("My Demo", [file("a.py", "print(1)")]);

  it("uploads, waits for admission and starts a session on the snapshot", async () => {
    const api = fakeApi(["admission_queued", "admitting", "admitted"]);
    const opened = await openLocalFolder(selection, api, progress(), fast);
    expect(opened).toEqual({
      repositoryId: "r1",
      snapshotId: "snap1",
      sessionId: "sess1",
    });
    expect(api.log).toEqual([
      "repo:My Demo",
      "reserve:r1:My Demo.zip:true",
      "put:s1:true",
      "session:r1:snap1",
    ]);
  });

  it("a rejected folder is reported with the server's reason and releases the reservation, with no session", async () => {
    const api = fakeApi(["admitting", "rejected"]);
    await expect(
      openLocalFolder(selection, api, progress(), fast),
    ).rejects.toMatchObject({
      code: "rejected",
      message: expect.stringContaining("unsafe path"),
    });
    expect(api.log).toContain("cancel:s1");
    expect(api.log.some((l) => l.startsWith("session:"))).toBe(false);
  });

  it("Cancel stops waiting, cancels the submission and starts no session", async () => {
    const controller = new AbortController();
    const api = fakeApi(["admitting"]);
    const slow = { pollMs: 0, sleep: async () => controller.abort() };
    await expect(
      openLocalFolder(selection, api, progress(controller.signal), slow),
    ).rejects.toMatchObject({ code: "cancelled" });
    expect(api.log).toContain("cancel:s1");
    expect(api.log.some((l) => l.startsWith("session:"))).toBe(false);
  });

  it("gives up after the timeout", async () => {
    const api = fakeApi(["admitting"]);
    await expect(
      openLocalFolder(selection, api, progress(), { ...fast, timeoutMs: -1 }),
    ).rejects.toBeInstanceOf(OpenFolderError);
    expect(api.log).toContain("cancel:s1");
  });

  it("a cancel before anything is uploaded creates nothing", async () => {
    const controller = new AbortController();
    controller.abort();
    const api = fakeApi(["admitted"]);
    await expect(
      openLocalFolder(selection, api, progress(controller.signal), fast),
    ).rejects.toMatchObject({ code: "cancelled" });
    expect(api.log).toEqual([]);
  });
});

describe("the address of an opened folder", () => {
  it("names the session, repository and snapshot, replaces an older session and keeps the chat choice", () => {
    const url = workbenchUrl(
      { repositoryId: "r", snapshotId: "s", sessionId: "x" },
      "http://h/vscode.html?session=old&chat=1",
    );
    expect(new URL(url).searchParams.get("session")).toBe("x");
    expect(new URL(url).searchParams.get("repo")).toBe("r");
    expect(new URL(url).searchParams.get("snapshot")).toBe("s");
    expect(new URL(url).searchParams.get("chat")).toBe("1"); // kept: it is a choice, not a session
  });
});

describe("clone a repository", () => {
  const withImport = (api: IntakeApi & { log: string[] }) => ({
    ...api,
    async importGitHub(url: string) {
      api.log.push(`import:${url}`);
      return { id: "s1", repository_id: "r1" };
    },
  });

  it("imports, waits for admission and starts a session", async () => {
    const api = withImport(fakeApi(["admitting", "admitted"]));
    const opened = await cloneRepository(
      "https://github.com/o/r",
      api,
      progress(),
      fast,
    );
    expect(opened).toEqual({
      repositoryId: "r1",
      snapshotId: "snap1",
      sessionId: "sess1",
    });
    expect(api.log).toEqual([
      "import:https://github.com/o/r",
      "session:r1:snap1",
    ]);
  });

  it("a rejected import is reported and its submission released, with no session", async () => {
    const api = withImport(fakeApi(["rejected"]));
    await expect(
      cloneRepository("https://github.com/o/r", api, progress(), fast),
    ).rejects.toMatchObject({ code: "rejected" });
    expect(api.log).toContain("cancel:s1");
    expect(api.log.some((l) => l.startsWith("session:"))).toBe(false);
  });
});
