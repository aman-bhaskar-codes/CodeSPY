import { createHash } from "node:crypto";

export type Author = "agent" | "user";

/** A refusal with the HTTP status and JSON body the real files route answers with. */
export class WorkspaceError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    readonly extra: Record<string, unknown> = {},
  ) {
    super(code);
  }

  get body(): Record<string, unknown> {
    return { code: this.code, ...this.extra };
  }
}

export interface ConflictInfo {
  path: string;
  expected_hash: string;
  actual_hash: string;
  author_of_actual: Author;
}

export const MAX_FILE_BYTES = 1024 * 1024;

export const DEMO_FILES: Record<string, string> = {
  "pyproject.toml":
    '[tool.pytest.ini_options]\ntestpaths = ["backend/tests"]\n',
  "backend/tests/test_auth.py":
    "from backend.app.auth import is_expired, too_old\n" +
    "from backend.app.tokens import lifetime\n\n\n" +
    "def test_expiry_includes_the_boundary():\n    assert is_expired(10, 10)\n\n\n" +
    "def test_age_limit_includes_the_boundary():\n    assert too_old(5, 5)\n\n\n" +
    "def test_token_lifetime():\n    assert lifetime(3600) == 3600\n",
  "backend/app/auth.py":
    '"""Session expiry rules."""\n\n\n' +
    "def is_expired(now, exp):\n" +
    '    """A token is expired from the moment of its expiry."""\n' +
    "    if now > exp:\n" +
    "        return True\n" +
    "    return False\n\n\n" +
    "# The limits below are checked on every request.\n" +
    "# Keep them cheap: no I/O, no logging.\n" +
    "# They are part of the public behaviour of the API.\n" +
    "# Changing them needs a note in the changelog.\n" +
    "# The age is measured in whole seconds.\n" +
    "# A negative age is treated as zero by the caller.\n\n\n" +
    "def too_old(age, limit):\n" +
    "    return age > limit\n",
  "backend/app/tokens.py":
    '"""Token lifetimes."""\n\n\ndef lifetime(base):\n    ttl = base - 1\n    return ttl\n',
};

export const sha256 = (content: string): string =>
  createHash("sha256").update(content, "utf8").digest("hex");

const size = (content: string) => Buffer.byteLength(content, "utf8");

/** The checks every path goes through, in the real route's order. */
function checkPath(path: unknown): string {
  if (
    typeof path !== "string" ||
    path === "" ||
    path.startsWith("/") ||
    path.includes("\\") ||
    path.split("/").includes("..")
  )
    throw new WorkspaceError(422, "path_rejected");
  const base = path.split("/").at(-1) ?? "";
  if (base.startsWith(".env") || base.endsWith(".pem") || base.endsWith(".key"))
    throw new WorkspaceError(403, "sensitive_path");
  return path;
}

interface Entry {
  content: string;
  lastAuthor: Author;
}

/**
 * One session's virtual workspace: the demo files, who last wrote each, and the revision counter shared
 * with the scenario's `workspace.revision` events. It never emits events itself; callers do.
 */
export class WorkspaceFiles {
  /** The current workspace revision; 0 at the start. */
  revision = 0;
  private readonly files = new Map<string, Entry>();

  constructor() {
    for (const [path, content] of Object.entries(DEMO_FILES))
      this.files.set(path, { content, lastAuthor: "user" });
  }

  paths(): string[] {
    return [...this.files.keys()];
  }

  read(path: string): {
    path: string;
    content: string;
    sha256: string;
    size: number;
    revision: number;
  } {
    checkPath(path);
    const file = this.files.get(path);
    if (!file) throw new WorkspaceError(404, "file_not_found");
    if (size(file.content) > MAX_FILE_BYTES)
      throw new WorkspaceError(413, "file_too_large");
    return {
      path,
      content: file.content,
      sha256: sha256(file.content),
      size: size(file.content),
      revision: this.revision,
    };
  }

  /** Content of a file without the route's checks (for tests and the scenario). */
  peek(path: string): string | undefined {
    return this.files.get(path)?.content;
  }

  authorOf(path: string): Author | undefined {
    return this.files.get(path)?.lastAuthor;
  }

  /**
   * A user save. `baseHash` null creates (the file must not exist). Throws `WorkspaceError` (409 carries
   * the conflict fields in `extra`). An identical save is a no-op and does not advance the revision.
   */
  save(
    path: string,
    content: string,
    baseHash: string | null,
  ): { path: string; sha256: string; revision: number; changed: boolean } {
    checkPath(path);
    if (typeof content !== "string")
      throw new WorkspaceError(422, "invalid_request");
    if (size(content) > MAX_FILE_BYTES)
      throw new WorkspaceError(413, "file_too_large");
    const current = this.files.get(path);
    const actual = current ? sha256(current.content) : null;
    if (actual !== baseHash) {
      throw new WorkspaceError(409, "workspace_conflict", {
        path,
        expected_hash: baseHash,
        actual_hash: actual,
        author_of_actual: current?.lastAuthor ?? "user",
      });
    }
    if (current && current.content === content)
      return { path, sha256: actual!, revision: this.revision, changed: false };
    this.files.set(path, { content, lastAuthor: "user" });
    this.revision += 1;
    return {
      path,
      sha256: sha256(content),
      revision: this.revision,
      changed: true,
    };
  }

  /** The agent writes a file (or creates it); returns the new revision. */
  agentWrite(
    path: string,
    content: string,
  ): { sha256: string; revision: number } {
    checkPath(path);
    if (size(content) > MAX_FILE_BYTES)
      throw new WorkspaceError(413, "file_too_large");
    this.files.set(path, { content, lastAuthor: "agent" });
    this.revision += 1;
    return { sha256: sha256(content), revision: this.revision };
  }

  /** Replaces the first `search` in a file the scenario patches; false when it is not there. */
  agentReplace(path: string, search: string, replace: string): boolean {
    const file = this.files.get(path);
    if (!file || !file.content.includes(search)) return false;
    this.files.set(path, {
      content: file.content.replace(search, () => replace),
      lastAuthor: "agent",
    });
    return true;
  }
}
