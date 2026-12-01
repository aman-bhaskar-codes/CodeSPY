import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { KeyboardShortcuts } from "./KeyboardShortcuts";

afterEach(cleanup);

function mount(overrides: Record<string, string[]> = {}) {
  const onChange = vi.fn();
  render(
    <KeyboardShortcuts
      open
      overrides={overrides}
      onChange={onChange}
      onClose={() => {}}
    />,
  );
  return onChange;
}
const change = (name: string) =>
  fireEvent.click(
    screen.getByRole("button", { name: `Change shortcut for ${name}` }),
  );

it("lists every command with its keys", () => {
  mount();
  expect(
    screen.getByRole("rowheader", { name: "Go to file" }).closest("tr"),
  ).toHaveTextContent("Ctrl+P");
  expect(
    screen.getByRole("button", { name: "Reset all shortcuts" }),
  ).toBeDisabled();
});

it("records a new chord for a command", () => {
  const onChange = mount();
  change("Go to file");
  fireEvent.keyDown(
    screen.getByRole("button", { name: "Press the new keys for Go to file" }),
    {
      key: "e",
      code: "KeyE",
      ctrlKey: true,
    },
  );
  expect(onChange).toHaveBeenCalledWith({ "file.quickOpen": ["Mod+E"] });
});

it("refuses a chord that another command already uses, and a bare key", () => {
  const onChange = mount();
  change("Go to file");
  const box = screen.getByRole("button", {
    name: "Press the new keys for Go to file",
  });
  fireEvent.keyDown(box, { key: "B", code: "KeyB", ctrlKey: true });
  expect(screen.getByRole("alert")).toHaveTextContent(
    "already used by Toggle explorer",
  );
  fireEvent.keyDown(box, { key: "x", code: "KeyX" });
  expect(screen.getByRole("alert")).toHaveTextContent("Use Ctrl or Cmd");
  expect(onChange).not.toHaveBeenCalled();
});

it("resets one command or all of them", () => {
  const onChange = mount({
    "file.quickOpen": ["Mod+E"],
    "symbol.goto": ["Mod+Shift+K"],
  });
  expect(screen.getAllByText("(changed)")).toHaveLength(2);
  fireEvent.click(
    screen.getByRole("button", { name: "Reset shortcut for Go to file" }),
  );
  expect(onChange).toHaveBeenLastCalledWith({ "symbol.goto": ["Mod+Shift+K"] });
  fireEvent.click(screen.getByRole("button", { name: "Reset all shortcuts" }));
  expect(onChange).toHaveBeenLastCalledWith({});
});
