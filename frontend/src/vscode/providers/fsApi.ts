/** HTTP client for the workspace file system routes (`/api/v1/agent-sessions/{id}/fs/*`). No editor imports. */

export interface FsStat {
  type: "file" | "directory";
  size: number;
  mtime: number;
  hash: string | null;
  readonly: boolean;
}
export interface FsEntry {
  name: string;
  type: "file" | "directory";
  hash: string | null;
}

export class FsHttpError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    readonly body: Record<string, unknown> = {},
  ) {
    super(code);
  }
}

export interface FsApiOptions {
  sessionId: string;
  /** The CSRF token for writes (read when a write is made, so a refreshed token is used). */
  csrf: () => string;
  fetchImpl?: typeof fetch;
}

export interface FsSearchOptions {
  regex: boolean;
  case: boolean;
  word: boolean;
  include: string[];
  exclude: string[];
  limit: number;
}
export interface FsSearchMatch {
  path: string;
  line: number;
  text: string;
}

export interface FsChange {
  path: string;
  status: "A" | "M" | "D";
}

export interface FsApi {
  changes(
    signal?: AbortSignal,
  ): Promise<{ changes: FsChange[]; truncated: boolean }>;
  base(path: string): Promise<{ data: Uint8Array; hash: string }>;
  search(
    query: string,
    options: FsSearchOptions,
    signal?: AbortSignal,
  ): Promise<{ matches: FsSearchMatch[]; truncated: boolean }>;
  files(signal?: AbortSignal): Promise<{ paths: string[]; truncated: boolean }>;
  stat(path: string): Promise<FsStat>;
  dir(path: string): Promise<FsEntry[]>;
  read(path: string): Promise<{ data: Uint8Array; hash: string }>;
  write(
    path: string,
    data: Uint8Array,
    options: { create: boolean; overwrite: boolean; ifMatch?: string | null },
  ): Promise<{ hash: string; revision: number }>;
  mkdir(path: string): Promise<void>;
  remove(path: string, recursive: boolean): Promise<void>;
  rename(from: string, to: string, overwrite: boolean): Promise<void>;
  copy(from: string, to: string, overwrite: boolean): Promise<void>;
}

/** The workspace root is ``.``; every other path is relative with no leading slash. */
export function toApiPath(uriPath: string): string {
  const trimmed = uriPath.replace(/^\/+/, "").replace(/\/+$/, "");
  return trimmed === "" ? "." : trimmed;
}

export function createFsApi(options: FsApiOptions): FsApi {
  const doFetch = options.fetchImpl ?? fetch.bind(globalThis);
  const base = `/api/v1/agent-sessions/${encodeURIComponent(options.sessionId)}/fs`;

  async function call(
    op: string,
    init: RequestInit & {
      query?: Record<string, string>;
      params?: URLSearchParams;
    },
  ): Promise<Response> {
    const query = (
      init.params ?? new URLSearchParams(init.query ?? {})
    ).toString();
    const response = await doFetch(`${base}/${op}${query ? `?${query}` : ""}`, {
      ...init,
      credentials: "same-origin",
      redirect: "error",
    });
    if (!response.ok) {
      const body = (await response.json().catch(() => ({}))) as Record<
        string,
        unknown
      >;
      if (response.status === 401 && typeof window !== "undefined")
        window.dispatchEvent(new Event("codespy:access-required"));
      throw new FsHttpError(
        response.status,
        typeof body.code === "string" ? body.code : "request_failed",
        body,
      );
    }
    return response;
  }

  const post = (op: string, body: unknown) =>
    call(op, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": options.csrf(),
        "Idempotency-Key": crypto.randomUUID(),
      },
      body: JSON.stringify(body),
    });

  return {
    async search(query, options, signal) {
      const params = new URLSearchParams({
        q: query,
        regex: String(options.regex),
        case: String(options.case),
        word: String(options.word),
        limit: String(options.limit),
      });
      for (const g of options.include) params.append("include", g);
      for (const g of options.exclude) params.append("exclude", g);
      const response = await call("search", { signal, params });
      return (await response.json()) as {
        matches: FsSearchMatch[];
        truncated: boolean;
      };
    },
    async changes(signal) {
      return (await (await call("changes", { signal })).json()) as {
        changes: FsChange[];
        truncated: boolean;
      };
    },
    async base(path) {
      const response = await call("base", { query: { path } });
      const etag = response.headers.get("ETag") ?? "";
      return {
        data: new Uint8Array(await response.arrayBuffer()),
        hash: etag.replace(/^W\//, "").replace(/"/g, ""),
      };
    },
    async files(signal) {
      return (await (await call("files", { signal })).json()) as {
        paths: string[];
        truncated: boolean;
      };
    },
    async stat(path) {
      return (await (await call("stat", { query: { path } })).json()) as FsStat;
    },
    async dir(path) {
      const entries: FsEntry[] = [];
      let cursor: string | null = null;
      do {
        const query: Record<string, string> = { path };
        if (cursor) query.cursor = cursor;
        const page = (await (await call("dir", { query })).json()) as {
          entries: FsEntry[];
          next_cursor: string | null;
        };
        entries.push(...page.entries);
        cursor = page.next_cursor;
      } while (cursor);
      return entries;
    },
    async read(path) {
      const response = await call("file", { query: { path } });
      const etag = response.headers.get("ETag") ?? "";
      return {
        data: new Uint8Array(await response.arrayBuffer()),
        hash: etag.replace(/^W\//, "").replace(/"/g, ""),
      };
    },
    async write(path, data, { create, overwrite, ifMatch }) {
      const headers: Record<string, string> = {
        "Content-Type": "application/octet-stream",
        "X-CSRF-Token": options.csrf(),
      };
      if (ifMatch) headers["If-Match"] = `"${ifMatch}"`;
      const response = await call("file", {
        method: "PUT",
        headers,
        body: data as BodyInit,
        query: { path, create: String(create), overwrite: String(overwrite) },
      });
      return (await response.json()) as { hash: string; revision: number };
    },
    async mkdir(path) {
      await post("mkdir", { path });
    },
    async remove(path, recursive) {
      await post("delete", { path, recursive });
    },
    async rename(from, to, overwrite) {
      await post("rename", { from, to, overwrite });
    },
    async copy(from, to, overwrite) {
      await post("copy", { from, to, overwrite });
    },
  };
}
