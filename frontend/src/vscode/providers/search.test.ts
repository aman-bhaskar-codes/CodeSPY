import { describe, expect, it } from "vitest";
import { fuzzyPath, globList, lineRegExp, matchRanges } from "./searchMatch";
import { WorkspaceSearchProvider } from "./workspaceSearch";
import type { FsApi } from "./fsApi";

describe("match ranges inside a line", () => {
  it("finds every literal match, case-insensitively unless asked, with one-based columns", () => {
    expect(matchRanges("return Return", { pattern: "return" })).toEqual([
      { startColumn: 1, endColumn: 7 },
      { startColumn: 8, endColumn: 14 },
    ]);
    expect(
      matchRanges("return Return", {
        pattern: "return",
        isCaseSensitive: true,
      }),
    ).toEqual([{ startColumn: 1, endColumn: 7 }]);
  });

  it("treats a literal as text and a regex as a pattern; whole word needs word edges", () => {
    expect(matchRanges("a.b axb", { pattern: "a.b" })).toEqual([
      { startColumn: 1, endColumn: 4 },
    ]);
    expect(
      matchRanges("a.b axb", { pattern: "a.b", isRegExp: true }),
    ).toHaveLength(2);
    expect(
      matchRanges("cat concat cat", { pattern: "cat", isWordMatch: true }),
    ).toEqual([
      { startColumn: 1, endColumn: 4 },
      { startColumn: 12, endColumn: 15 },
    ]);
  });

  it("never loops on an empty match and falls back to a visible range for a pattern JavaScript cannot parse", () => {
    expect(matchRanges("aaa", { pattern: "x*", isRegExp: true })).toEqual([
      { startColumn: 1, endColumn: 2 },
    ]);
    expect(lineRegExp({ pattern: "(", isRegExp: true })).toBeNull();
    expect(matchRanges("a(b", { pattern: "(", isRegExp: true })).toEqual([
      { startColumn: 1, endColumn: 2 },
    ]);
  });
});

describe("globs and file names", () => {
  it("keeps only the enabled globs, at most twenty", () => {
    expect(globList({ "**/*.py": true, "**/x": false })).toEqual(["**/*.py"]);
    expect(globList(undefined)).toEqual([]);
    expect(
      globList(
        Object.fromEntries(
          Array.from({ length: 30 }, (_, i) => [`g${i}`, true]),
        ),
      ).length,
    ).toBe(20);
  });

  it("matches the pattern's characters in order, ignoring case and spaces", () => {
    expect(fuzzyPath("src/Components/Button.tsx", "cobtn")).toBe(true);
    expect(fuzzyPath("src/app.py", "app py")).toBe(true);
    expect(fuzzyPath("src/app.py", "zz")).toBe(false);
    expect(fuzzyPath("anything", "")).toBe(true);
  });
});

function api(overrides: Partial<FsApi>): FsApi {
  return { ...(overrides as FsApi) };
}

describe("WorkspaceSearchProvider", () => {
  it("groups matching lines by file with highlight ranges and reports a cut-off", async () => {
    let seen: unknown;
    const provider = new WorkspaceSearchProvider(
      "codespy-workspace",
      api({
        async search(query, options) {
          seen = { query, options };
          return {
            matches: [
              { path: "a.py", line: 2, text: "    return 1" },
              { path: "a.py", line: 5, text: "return" },
              { path: "b/c.py", line: 1, text: "x return" },
            ],
            truncated: true,
          };
        },
      }),
    );
    const progress: string[] = [];
    const done = await provider.textSearch(
      {
        type: 2,
        contentPattern: { pattern: "return", isCaseSensitive: true },
        folderQueries: [],
        includePattern: { "**/*.py": true },
        excludePattern: { "tests/**": true, "dist/**": false },
        maxResults: 50,
      } as never,
      (p) => progress.push((p as { resource: { path: string } }).resource.path),
    );
    expect(seen).toEqual({
      query: "return",
      options: {
        regex: false,
        case: true,
        word: false,
        include: ["**/*.py"],
        exclude: ["tests/**"],
        limit: 50,
      },
    });
    expect(done.results.map((r) => r.resource.path)).toEqual([
      "/a.py",
      "/b/c.py",
    ]);
    expect(done.results[0].results).toHaveLength(2);
    expect(done.limitHit).toBe(true);
    expect(progress).toEqual(["/a.py", "/b/c.py"]);
    const first = done.results[0].results![0] as unknown as {
      rangeLocations: {
        source: {
          startLineNumber: number;
          startColumn: number;
          endColumn: number;
        };
      }[];
    };
    expect(first.rangeLocations[0].source).toMatchObject({
      startLineNumber: 2,
      startColumn: 5,
      endColumn: 11,
    });
  });

  it("answers a failed search with a message instead of an exception", async () => {
    const provider = new WorkspaceSearchProvider(
      "codespy-workspace",
      api({ search: async () => Promise.reject(new Error("x")) }),
    );
    const done = await provider.textSearch({
      type: 2,
      contentPattern: { pattern: "(" },
      folderQueries: [],
    } as never);
    expect(done.results).toEqual([]);
    expect((done as unknown as { messages: unknown[] }).messages).toHaveLength(
      1,
    );
  });

  it("lists workspace files for Quick Open by the loose name match and respects the limit", async () => {
    const provider = new WorkspaceSearchProvider(
      "codespy-workspace",
      api({
        files: async () => ({
          paths: [
            "src/app.py",
            "src/util.py",
            "README.md",
            "tests/test_app.py",
          ],
          truncated: false,
        }),
      }),
    );
    const found = await provider.fileSearch({
      type: 1,
      filePattern: "app",
      folderQueries: [],
    } as never);
    expect(found.results.map((r) => r.resource.path)).toEqual([
      "/src/app.py",
      "/tests/test_app.py",
    ]);
    const capped = await provider.fileSearch({
      type: 1,
      filePattern: "",
      maxResults: 2,
      folderQueries: [],
    } as never);
    expect(capped.results).toHaveLength(2);
    expect(capped.limitHit).toBe(true);
  });
});
