import { describe, expect, it } from "vitest";
import {
  COMMAND_TOOLS,
  finishLine,
  terminalName,
  toTerminalText,
} from "./agentTerminalText";

describe("agent terminals", () => {
  it("shows only the tools that run something", () => {
    expect(COMMAND_TOOLS.has("run_command")).toBe(true);
    expect(COMMAND_TOOLS.has("run_tests")).toBe(true);
    expect(COMMAND_TOOLS.has("read_file")).toBe(false);
    expect(COMMAND_TOOLS.has("apply_patch")).toBe(false);
  });

  it("turns line feeds into the CR LF a terminal needs, once", () => {
    expect(toTerminalText("a\nb\r\nc")).toBe("a\r\nb\r\nc");
  });

  it("names the terminal after what ran, cut to a tab", () => {
    expect(
      terminalName({
        tool: "run_command",
        argsPreview: "python3  -m   pytest",
      }),
    ).toBe("Agent: python3 -m pytest");
    expect(terminalName({ tool: "run_tests", argsPreview: "" })).toBe(
      "Agent: run_tests",
    );
    const long = terminalName({
      tool: "run_command",
      argsPreview: "x".repeat(200),
    });
    expect(long.length).toBeLessThanOrEqual(8 + 48);
    expect(long.endsWith("…")).toBe(true);
  });

  it("ends with the outcome the agent reported", () => {
    expect(finishLine({ status: "ok", summary: "exit 0" })).toContain(
      "[ok] exit 0",
    );
    expect(finishLine({ status: "denied", summary: "" })).toContain(
      "[denied] denied",
    );
  });
});
