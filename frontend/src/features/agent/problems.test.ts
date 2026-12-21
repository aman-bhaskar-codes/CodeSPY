import { expect, it } from "vitest";
import { agentProblems } from "./problems";
import { emptyView, type AgentViewModel } from "./state/viewModel";

const view = (patch: Partial<AgentViewModel>): AgentViewModel => ({
  ...emptyView("s"),
  ...patch,
});

it("is empty for no session and for a quiet one", () => {
  expect(agentProblems(undefined)).toEqual([]);
  expect(agentProblems(view({}))).toEqual([]);
});

it("lists failing tests with their place, contradicted claims, failed tools, errors and conflicts", () => {
  const problems = agentProblems(
    view({
      tests: {
        t1: {
          toolCallId: "t1",
          runner: "pytest",
          passed: 1,
          failed: 1,
          skipped: 0,
          turn: 1,
          failures: [
            { name: "test_a", file: "tests/a.py", line: 7, message: "boom" },
          ],
        },
      },
      claims: {
        c1: {
          claim_id: "c1",
          kind: "observation",
          text: "login checks the password",
          verifier: "contradicted",
          provenance: [
            {
              kind: "source_range",
              path: "auth.py",
              start_line: 3,
              end_line: 4,
            },
          ],
        } as never,
        c2: {
          claim_id: "c2",
          kind: "inference",
          text: "fine",
          verifier: "verified",
        } as never,
      },
      tools: {
        x: {
          id: "x",
          tool: "run_tests",
          status: "timed_out",
          summary: "",
          turn: 1,
        } as never,
        y: {
          id: "y",
          tool: "read_file",
          status: "denied",
          summary: "",
          turn: 1,
        } as never,
      },
      errors: [
        {
          seq: 9,
          code: "boom",
          message: "It broke",
          retryable: false,
          scope: "turn",
          turn: 1,
        },
      ],
      conflicts: [
        {
          path: "a.py",
          actual_hash: "h",
          expected_hash: "g",
          author_of_actual: "user",
        },
      ],
    }),
  );
  expect(problems.map((p) => p.kind)).toEqual([
    "test",
    "claim",
    "tool",
    "error",
    "conflict",
  ]);
  expect(problems[0]).toMatchObject({ path: "tests/a.py", line: 7 });
  expect(problems[0]?.message).toContain("boom");
  expect(problems[1]).toMatchObject({ path: "auth.py", line: 3 });
  expect(problems[2]?.message).toBe("run_tests timed out");
});

it("counts only the latest test run of a runner: a failure a later run no longer shows is fixed", () => {
  const run = (id: string, failed: number) => ({
    toolCallId: id,
    runner: "pytest",
    passed: 3 - failed,
    failed,
    skipped: 0,
    turn: 1,
    failures: failed
      ? [{ name: "test_a", file: "tests/a.py", line: 7, message: "boom" }]
      : [],
  });
  const failing = view({ tests: { t1: run("t1", 1) } });
  expect(agentProblems(failing).map((p) => p.kind)).toEqual(["test"]);
  const fixed = view({ tests: { t1: run("t1", 1), t2: run("t2", 0) } });
  expect(agentProblems(fixed)).toEqual([]);
  const other = view({
    tests: { t1: run("t1", 1), t2: { ...run("t2", 0), runner: "jest" } },
  });
  expect(agentProblems(other).map((p) => p.kind)).toEqual(["test"]); // another runner does not clear pytest's failure
});

it("does not count a failed tool call that a later call of the same tool no longer shows", () => {
  const call = (id: string, status: string, args = "[a]", tool = "browser") =>
    ({ id, tool, status, argsPreview: args, summary: "", turn: 1 }) as never;
  const failedOnly = view({ tools: { a: call("a", "invalid") } });
  expect(agentProblems(failedOnly).map((p) => p.kind)).toEqual(["tool"]);
  const retried = view({
    tools: { a: call("a", "invalid"), b: call("b", "ok") },
  });
  expect(agentProblems(retried)).toEqual([]);
  // a re-check after a fix has other steps, and still clears the earlier failure
  const rechecked = view({
    tools: { a: call("a", "invalid"), b: call("b", "ok", "[other]") },
  });
  expect(agentProblems(rechecked)).toEqual([]);
  // another tool passing proves nothing about this one
  const elsewhere = view({
    tools: { a: call("a", "invalid"), b: call("b", "ok", "[a]", "run_tests") },
  });
  expect(agentProblems(elsewhere)).toHaveLength(1);
  const failedAgain = view({
    tools: { a: call("a", "ok"), b: call("b", "invalid") },
  });
  expect(agentProblems(failedAgain)).toHaveLength(1);
});
