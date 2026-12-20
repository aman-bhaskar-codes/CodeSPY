import { describe, expect, it } from "vitest";
import { ruleLabel, summariseBrowserCheck } from "./describe";

const batch = [
  { action: "fill", role: "textbox", name: "Task", value: "Trial alpha" },
  { action: "click", role: "button", name: "Add task" },
  { action: "assert_visible", role: "checkbox", name: "Trial alpha" },
  { action: "filter", role: "combobox", name: "Filter", value: "Open" },
  { action: "assert_hidden", role: "checkbox", name: "Trial alpha" },
];

describe("a browser check approval", () => {
  it("reads as one line per step", () => {
    const summary = summariseBrowserCheck(
      `Interactive preview on port 3000: ${JSON.stringify(batch)}`,
    );
    expect(summary?.title).toBe("Check the app in a browser on port 3000");
    expect(summary?.steps).toEqual([
      'Type "Trial alpha" into the Task box',
      "Click the Add task button",
      "Check that the Trial alpha checkbox is visible",
      'Choose "Open" in the Filter list',
      "Check that the Trial alpha checkbox is hidden",
    ]);
  });

  it.each([
    undefined,
    "Run pytest",
    "Interactive preview on port 3000: not json",
    "Interactive preview on port 3000: []",
    'Interactive preview on port 3000: [{"action":"teleport"}]',
  ])("is left alone when it is not a clean browser check (%s)", (preview) => {
    expect(summariseBrowserCheck(preview)).toBeNull();
  });
});

describe("an always-allow rule", () => {
  it("is named in words when it is a known one, else by its own name", () => {
    expect(ruleLabel("run_session_browser_actions")).toBe(
      "browser checks in the preview",
    );
    expect(ruleLabel("run_session_browser_actions *")).toBe(
      "browser checks in the preview",
    );
    expect(ruleLabel("run_tests pytest")).toBe("run_tests pytest");
  });
});
