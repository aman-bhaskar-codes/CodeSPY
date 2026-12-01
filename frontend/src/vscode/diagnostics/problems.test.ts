import { describe, expect, it } from "vitest";
import type { AgentProblem } from "../../features/agent/problems";
import { signature, toDiagnosticGroups, workspacePath } from "./problems";

const p = (
  kind: AgentProblem["kind"],
  message: string,
  path?: string,
  line?: number,
): AgentProblem => ({
  id: `${kind}:${message}`,
  kind,
  message,
  path,
  line,
});

describe("agent problems as diagnostics", () => {
  it("groups by file with severities, lines and a stable order, and keeps file-less problems last", () => {
    const groups = toDiagnosticGroups([
      p("tool", "run_tests timed out"),
      p("test", "pytest: test_a — assert False", "tests/test_a.py", 12),
      p("claim", "Contradicted claim: it is fine", "src/app.py", 4),
      p("test", "pytest: test_b", "tests/test_a.py", 30),
      p("conflict", "Edit conflict in src/app.py", "src/app.py"),
    ]);
    expect(groups.map((g) => g.path)).toEqual([
      "src/app.py",
      "tests/test_a.py",
      null,
    ]);
    expect(groups[0].items).toEqual([
      {
        message: "Contradicted claim: it is fine",
        line: 4,
        severity: "warning",
        code: "claim",
      },
      {
        message: "Edit conflict in src/app.py",
        line: undefined,
        severity: "error",
        code: "conflict",
      },
    ]);
    expect(groups[1].items.map((i) => [i.line, i.severity])).toEqual([
      [12, "error"],
      [30, "error"],
    ]);
    expect(groups[2].items[0]).toMatchObject({
      severity: "warning",
      code: "tool",
      line: undefined,
    });
  });

  it("treats a path the workspace could not hold as no file", () => {
    expect(workspacePath("./src/a.py")).toBe("src/a.py");
    expect(workspacePath("/src/a.py")).toBe("src/a.py");
    expect(workspacePath("../etc/passwd")).toBeNull();
    expect(workspacePath("a//b")).toBeNull();
    expect(workspacePath("")).toBeNull();
    expect(toDiagnosticGroups([p("test", "x", "../evil", 3)])).toEqual([
      {
        path: null,
        items: [
          { message: "x", line: undefined, severity: "error", code: "test" },
        ],
      },
    ]);
  });

  it("has a signature that moves only when the problems do", () => {
    const a = toDiagnosticGroups([p("test", "x", "a.py", 1)]);
    expect(signature(a)).toBe(
      signature(toDiagnosticGroups([p("test", "x", "a.py", 1)])),
    );
    expect(signature(a)).not.toBe(
      signature(toDiagnosticGroups([p("test", "x", "a.py", 2)])),
    );
    expect(signature(toDiagnosticGroups([]))).toBe("[]");
  });
});
