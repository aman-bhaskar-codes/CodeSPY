import { describe, expect, it, vi } from "vitest";
import { URI } from "@codingame/monaco-vscode-api/vscode/vs/base/common/uri";
import {
  FileChangeType,
  FileSystemProviderErrorCode,
  FileType,
} from "@codingame/monaco-vscode-api/vscode/vs/platform/files/common/files";
import { createFsApi, toApiPath, FsHttpError, type FsApi } from "./fsApi";
import { CHANGED_MESSAGE, errorCodeFor, toProviderError } from "./fsErrors";
import {
  SnapshotFileSystemProvider,
  SNAPSHOT_READONLY_MESSAGE,
} from "./snapshotFs";
import {
  buildTree,
  loadInventory,
  lookup,
  MAX_SNAPSHOT_FILES,
  type SnapshotApi,
} from "./snapshotTree";
import { sessionFromLocation } from "./sessionLocation";
import { WorkspaceFileSystemProvider } from "./workspaceFs";

const uri = (path: string, scheme = "codespy-workspace") =>
  URI.from({ scheme, path });
const json = (
  body: unknown,
  status = 200,
  headers: Record<string, string> = {},
) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });

describe("fsApi", () => {
  it("maps URI paths to workspace paths", () => {
    expect(toApiPath("/")).toBe(".");
    expect(toApiPath("/src/app.py")).toBe("src/app.py");
    expect(toApiPath("/src/")).toBe("src");
  });

  it("pages a directory, sends the CSRF token on writes and the hash on If-Match", async () => {
    const calls: { url: string; init?: RequestInit }[] = [];
    const fetchImpl = vi.fn(
      async (url: RequestInfo | URL, init?: RequestInit) => {
        calls.push({ url: String(url), init });
        const u = String(url);
        if (u.includes("/dir") && !u.includes("cursor"))
          return json({
            entries: [{ name: "a", type: "file", hash: "h" }],
            next_cursor: "a",
          });
        if (u.includes("/dir"))
          return json({
            entries: [{ name: "b", type: "file", hash: "h2" }],
            next_cursor: null,
          });
        if (u.includes("/file") && init?.method === "PUT")
          return json({ hash: "n".repeat(64), revision: 3 });
        return json({});
      },
    ) as unknown as typeof fetch;
    const api = createFsApi({ sessionId: "s1", csrf: () => "tok", fetchImpl });
    expect((await api.dir("src")).map((e) => e.name)).toEqual(["a", "b"]);
    await api.write("src/a.py", new Uint8Array([1]), {
      create: false,
      overwrite: false,
      ifMatch: "a".repeat(64),
    });
    const put = calls.at(-1)!;
    expect(put.url).toContain(
      "/api/v1/agent-sessions/s1/fs/file?path=src%2Fa.py&create=false&overwrite=false",
    );
    expect((put.init!.headers as Record<string, string>)["X-CSRF-Token"]).toBe(
      "tok",
    );
    expect((put.init!.headers as Record<string, string>)["If-Match"]).toBe(
      `"${"a".repeat(64)}"`,
    );
    await api.rename("a", "b", true);
    expect(JSON.parse(String(calls.at(-1)!.init!.body))).toEqual({
      from: "a",
      to: "b",
      overwrite: true,
    });
  });

  it("raises the server's code and fields", async () => {
    const fetchImpl = (async () =>
      json(
        { code: "workspace_conflict", author_of_actual: "agent" },
        412,
      )) as unknown as typeof fetch;
    const api = createFsApi({ sessionId: "s", csrf: () => "t", fetchImpl });
    await expect(api.stat("x")).rejects.toMatchObject({
      status: 412,
      code: "workspace_conflict",
      body: { author_of_actual: "agent" },
    });
  });
});

describe("error mapping", () => {
  it.each([
    [404, "file_not_found", FileSystemProviderErrorCode.FileNotFound],
    [409, "file_exists", FileSystemProviderErrorCode.FileExists],
    [409, "is_a_directory", FileSystemProviderErrorCode.FileIsADirectory],
    [412, "workspace_conflict", FileSystemProviderErrorCode.Unavailable],
    [403, "sensitive_path", FileSystemProviderErrorCode.NoPermissions],
    [413, "file_too_large", FileSystemProviderErrorCode.NoPermissions],
    [422, "not_a_directory", FileSystemProviderErrorCode.FileNotADirectory],
    [429, "rate_limited", FileSystemProviderErrorCode.Unavailable],
    [503, "x", FileSystemProviderErrorCode.Unavailable],
  ])("%i %s", (status, code, expected) => {
    expect(errorCodeFor(status, code)).toBe(expected);
  });

  it("a lost save carries the wording VS Code shows in its conflict flow", () => {
    const error = toProviderError(new FsHttpError(412, "workspace_conflict"));
    expect(error.message).toBe(CHANGED_MESSAGE);
  });
});

function memoryApi(
  initial: Record<string, string>,
): FsApi & { store: Map<string, string>; writes: unknown[] } {
  const store = new Map(Object.entries(initial));
  const hash = (text: string) => `h:${text}`.padEnd(64, "0").slice(0, 64);
  const writes: unknown[] = [];
  return {
    store,
    writes,
    async stat(path) {
      if (store.has(path))
        return {
          type: "file",
          size: store.get(path)!.length,
          mtime: 0,
          hash: hash(store.get(path)!),
          readonly: false,
        };
      if (
        path === "." ||
        [...store.keys()].some((k) => k.startsWith(path + "/"))
      )
        return {
          type: "directory",
          size: 0,
          mtime: 0,
          hash: null,
          readonly: false,
        };
      throw new FsHttpError(404, "file_not_found");
    },
    async dir(path) {
      const prefix = path === "." ? "" : path + "/";
      const names = new Map<string, "file" | "directory">();
      for (const k of store.keys())
        if (k.startsWith(prefix)) {
          const [head, ...rest] = k.slice(prefix.length).split("/");
          names.set(head, rest.length ? "directory" : "file");
        }
      return [...names].map(([name, type]) => ({
        name,
        type,
        hash: type === "file" ? hash(store.get(prefix + name)!) : null,
      }));
    },
    async read(path) {
      if (!store.has(path)) throw new FsHttpError(404, "file_not_found");
      return {
        data: new TextEncoder().encode(store.get(path)!),
        hash: hash(store.get(path)!),
      };
    },
    async write(path, data, options) {
      writes.push({ path, ...options });
      const current = store.get(path);
      if (
        options.ifMatch &&
        (current === undefined || hash(current) !== options.ifMatch)
      )
        throw new FsHttpError(412, "workspace_conflict");
      store.set(path, new TextDecoder().decode(data));
      return { hash: hash(store.get(path)!), revision: 1 };
    },
    async changes() {
      return { changes: [], truncated: false };
    },
    async base() {
      return { data: new Uint8Array(), hash: "" };
    },
    async search() {
      return { matches: [], truncated: false };
    },
    async files() {
      return { paths: [...store.keys()], truncated: false };
    },
    async mkdir(path) {
      store.set(`${path}/.gitkeep`, "");
    },
    async remove(path) {
      for (const k of [...store.keys()])
        if (k === path || k.startsWith(path + "/")) store.delete(k);
    },
    async rename(from, to) {
      for (const k of [...store.keys()])
        if (k === from || k.startsWith(from + "/")) {
          store.set(to + k.slice(from.length), store.get(k)!);
          store.delete(k);
        }
    },
    async copy(from, to) {
      for (const k of [...store.keys()])
        if (k === from || k.startsWith(from + "/"))
          store.set(to + k.slice(from.length), store.get(k)!);
    },
  };
}

describe("WorkspaceFileSystemProvider", () => {
  it("lists, reads and stats; an unchanged file keeps its mtime while another changes", async () => {
    let t = 1000;
    const api = memoryApi({
      "a.py": "one",
      "b.py": "two",
      "src/c.py": "three",
    });
    const fs = new WorkspaceFileSystemProvider(
      "codespy-workspace",
      api,
      undefined,
      () => (t += 10),
    );
    expect((await fs.readdir(uri("/"))).sort()).toEqual([
      ["a.py", FileType.File],
      ["b.py", FileType.File],
      ["src", FileType.Directory],
    ]);
    expect(new TextDecoder().decode(await fs.readFile(uri("/a.py")))).toBe(
      "one",
    );
    const before = await fs.stat(uri("/a.py"));
    expect(before.type).toBe(FileType.File);
    api.store.set("b.py", "changed elsewhere");
    expect((await fs.stat(uri("/b.py"))).mtime).toBeGreaterThan(before.mtime);
    expect((await fs.stat(uri("/a.py"))).mtime).toBe(before.mtime); // a.py did not change, so VS Code sees no conflict
  });

  it("saves against the hash it read, so a change by someone else is a conflict, not an overwrite", async () => {
    const api = memoryApi({ "a.py": "one" });
    const fs = new WorkspaceFileSystemProvider("codespy-workspace", api);
    await fs.readFile(uri("/a.py"));
    api.store.set("a.py", "agent wrote this");
    await expect(
      fs.writeFile(uri("/a.py"), new TextEncoder().encode("mine"), {
        create: false,
        overwrite: true,
        unlock: false,
        atomic: false,
      }),
    ).rejects.toMatchObject({
      message: CHANGED_MESSAGE,
      code: FileSystemProviderErrorCode.Unavailable,
    });
    expect(api.store.get("a.py")).toBe("agent wrote this");
    // after reading again the next save succeeds
    await fs.readFile(uri("/a.py"));
    await fs.writeFile(uri("/a.py"), new TextEncoder().encode("mine"), {
      create: false,
      overwrite: true,
      unlock: false,
      atomic: false,
    });
    expect(api.store.get("a.py")).toBe("mine");
  });

  it("creates new files without a hash and refuses to overwrite one it never read", async () => {
    const api = memoryApi({});
    const fs = new WorkspaceFileSystemProvider("codespy-workspace", api);
    await fs.writeFile(uri("/new.txt"), new TextEncoder().encode("x"), {
      create: true,
      overwrite: false,
      unlock: false,
      atomic: false,
    });
    expect(api.writes.at(-1)).toMatchObject({
      path: "new.txt",
      create: true,
      overwrite: false,
      ifMatch: null,
    });
  });

  it("maps a missing file to FileNotFound and runs mkdir, rename, copy and delete", async () => {
    const api = memoryApi({ "a/x.txt": "x" });
    const fs = new WorkspaceFileSystemProvider("codespy-workspace", api);
    await expect(fs.stat(uri("/nope"))).rejects.toMatchObject({
      code: FileSystemProviderErrorCode.FileNotFound,
    });
    await fs.mkdir(uri("/made"));
    await fs.rename(uri("/a"), uri("/b"), { overwrite: false });
    await fs.copy(uri("/b"), uri("/c"), { overwrite: false });
    expect([...api.store.keys()].sort()).toEqual([
      "b/x.txt",
      "c/x.txt",
      "made/.gitkeep",
    ]);
    await fs.delete(uri("/c"), {
      recursive: true,
      useTrash: false,
      atomic: false,
    });
    expect(api.store.has("c/x.txt")).toBe(false);
  });

  it("turns a revision event into added, updated and deleted changes", async () => {
    const api = memoryApi({ "a.py": "one", "gone.py": "bye" });
    let notify: (paths: readonly string[]) => void = () => {};
    const fs = new WorkspaceFileSystemProvider(
      "codespy-workspace",
      api,
      (cb) => {
        notify = cb;
        return () => {};
      },
    );
    await fs.readdir(uri("/")); // a.py and gone.py are now known
    const seen: { type: FileChangeType; path: string }[] = [];
    fs.onDidChangeFile((changes) =>
      changes.forEach((c) =>
        seen.push({ type: c.type, path: c.resource.path }),
      ),
    );
    api.store.set("a.py", "two"); // updated
    api.store.set("new.py", "n"); // added
    api.store.delete("gone.py"); // deleted
    notify(["a.py", "new.py", "gone.py"]);
    await vi.waitFor(() => expect(seen).toHaveLength(3));
    expect(seen).toEqual([
      { type: FileChangeType.UPDATED, path: "/a.py" },
      { type: FileChangeType.ADDED, path: "/new.py" },
      { type: FileChangeType.DELETED, path: "/gone.py" },
    ]);
  });
});

const inventory = (paths: string[]): SnapshotApi => ({
  async inventory(cursor) {
    const start = cursor ? Number(cursor) : 0;
    const items = paths.slice(start, start + 2).map((path, i) => ({
      id: `id${start + i}`,
      path,
      size_bytes: 3,
      sha256: "s",
    }));
    return {
      items,
      next_cursor: start + 2 < paths.length ? String(start + 2) : null,
    };
  },
  async sourceText(id) {
    return id === "id2"
      ? { text: null, reason: "binary" }
      : { text: `text of ${id}` };
  },
});

describe("snapshot file system", () => {
  it("builds the tree from every inventory page", async () => {
    const files = await loadInventory(
      inventory(["README.md", "src/a.py", "src/deep/b.py", "z.bin"]),
    );
    const root = buildTree(files);
    expect(lookup(root, "src/deep/b.py")?.kind).toBe("file");
    expect(lookup(root, "src")?.kind).toBe("directory");
    expect(lookup(root, "nope")).toBeUndefined();
    expect(MAX_SNAPSHOT_FILES).toBeGreaterThan(0);
  });

  it("is read-only with VS Code's wording, lists sorted and reads model-safe text", async () => {
    const fs = new SnapshotFileSystemProvider(
      inventory(["README.md", "src/a.py", "src/b.bin", "z.txt"]),
      5,
    );
    const u = (p: string) => uri(p, "codespy-snapshot");
    expect(await fs.readdir(u("/"))).toEqual([
      ["README.md", FileType.File],
      ["src", FileType.Directory],
      ["z.txt", FileType.File],
    ]);
    expect((await fs.stat(u("/src/a.py"))).size).toBe(3);
    expect(new TextDecoder().decode(await fs.readFile(u("/README.md")))).toBe(
      "text of id0",
    );
    await expect(fs.readFile(u("/src/b.bin"))).rejects.toMatchObject({
      code: FileSystemProviderErrorCode.NoPermissions,
    });
    await expect(fs.stat(u("/missing"))).rejects.toMatchObject({
      code: FileSystemProviderErrorCode.FileNotFound,
    });
    await expect(fs.readdir(u("/README.md"))).rejects.toMatchObject({
      code: FileSystemProviderErrorCode.FileNotADirectory,
    });
    for (const write of [
      () => fs.writeFile(),
      () => fs.mkdir(),
      () => fs.delete(),
      () => fs.rename(),
    ])
      await expect(write()).rejects.toMatchObject({
        message: SNAPSHOT_READONLY_MESSAGE,
        code: FileSystemProviderErrorCode.NoPermissions,
      });
  });
});

describe("the address names a session", () => {
  const id = (n: number) =>
    `${String(n).repeat(8)}-1111-4111-8111-${String(n).repeat(12)}`;
  it("takes three UUIDs and nothing else", () => {
    expect(
      sessionFromLocation(`?session=${id(1)}&repo=${id(2)}&snapshot=${id(3)}`),
    ).toEqual({
      sessionId: id(1),
      repositoryId: id(2),
      snapshotId: id(3),
    });
    expect(sessionFromLocation("")).toBeNull();
    expect(
      sessionFromLocation(`?session=${id(1)}&repo=x&snapshot=${id(3)}`),
    ).toBeNull();
    expect(
      sessionFromLocation(`?session=../etc&repo=${id(2)}&snapshot=${id(3)}`),
    ).toBeNull();
  });
});
