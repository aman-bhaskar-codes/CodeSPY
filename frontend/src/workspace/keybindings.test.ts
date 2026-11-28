import { describe, expect, it } from "vitest";
import {
  DEFAULT_BINDINGS,
  KeybindingRegistry,
  chordFromEvent,
  displayKey,
  parseKey,
  type KeyContext,
} from "./keybindings";

const base: KeyContext = {
  editable: false,
  dialog: false,
  agent: true,
  file: true,
};
const press = (init: KeyboardEventInit) => new KeyboardEvent("keydown", init);

describe("keybindings", () => {
  it("parses chords and rejects nonsense", () => {
    expect(parseKey("Mod+Shift+P")).toMatchObject({
      mod: true,
      shift: true,
      key: "p",
    });
    expect(parseKey("F6")).toMatchObject({ key: "f6" });
    expect(parseKey("Hyper+P")).toBeNull();
    expect(parseKey("Ctrl+")).toBeNull();
    expect(parseKey("Ctrl+Shift")).toBeNull();
  });

  it("finds commands for key presses and respects Shift exactly", () => {
    const r = new KeybindingRegistry();
    expect(r.find(press({ key: "p", ctrlKey: true }), base)).toBe(
      "file.quickOpen",
    );
    expect(
      r.find(press({ key: "P", ctrlKey: true, shiftKey: true }), base),
    ).toBe("workbench.commandPalette");
    expect(
      r.find(press({ key: "o", metaKey: true, shiftKey: true }), base),
    ).toBe("symbol.goto");
    expect(r.find(press({ key: "F1" }), base)).toBe("workbench.commandPalette");
    expect(r.find(press({ key: "F6", shiftKey: true }), base)).toBe(
      "workbench.previousPart",
    );
    expect(r.find(press({ key: "x", ctrlKey: true }), base)).toBeNull();
  });

  it("applies when-clauses", () => {
    const r = new KeybindingRegistry();
    const b = press({ key: "b", ctrlKey: true });
    expect(r.find(b, base)).toBe("view.toggleSidebar");
    expect(r.find(b, { ...base, editable: true })).toBeNull();
    expect(
      r.find(press({ key: "p", ctrlKey: true }), { ...base, dialog: true }),
    ).toBeNull();
    const o = press({ key: "o", ctrlKey: true, shiftKey: true });
    expect(r.find(o, { ...base, file: false })).toBeNull();
    const agent = press({
      key: "∫",
      code: "KeyB",
      ctrlKey: true,
      altKey: true,
    });
    expect(r.find(agent, base)).toBe("view.toggleAgent");
    expect(r.find(agent, { ...base, agent: false })).toBeNull();
  });

  it("uses overrides and ignores unusable ones", () => {
    const r = new KeybindingRegistry(DEFAULT_BINDINGS, {
      "file.quickOpen": ["Mod+E"],
      "symbol.goto": ["bogus+"],
    });
    expect(r.find(press({ key: "p", ctrlKey: true }), base)).toBeNull();
    expect(r.find(press({ key: "e", ctrlKey: true }), base)).toBe(
      "file.quickOpen",
    );
    expect(r.keysFor("symbol.goto")).toEqual(["Mod+Shift+O"]);
  });

  it("shows keys per platform", () => {
    expect(displayKey("Mod+Shift+P", "other")).toBe("Ctrl+Shift+P");
    expect(displayKey("Mod+Shift+P", "mac")).toBe("⌘⇧P");
    expect(displayKey("F1", "other")).toBe("F1");
  });

  it("reports conflicts between commands that apply in the same place", () => {
    expect(new KeybindingRegistry().conflicts()).toEqual([]);
    const r = new KeybindingRegistry(DEFAULT_BINDINGS, {
      "file.quickOpen": ["Mod+Shift+P"],
    });
    expect(r.conflicts()[0]?.ids).toEqual([
      "workbench.commandPalette",
      "file.quickOpen",
    ]);
  });
});

it("records a chord from a key press, refusing bare keys and lone modifiers", () => {
  expect(chordFromEvent(press({ key: "e", code: "KeyE", ctrlKey: true }))).toBe(
    "Mod+E",
  );
  expect(
    chordFromEvent(
      press({ key: "k", code: "KeyK", metaKey: true, shiftKey: true }),
    ),
  ).toBe("Mod+Shift+K");
  expect(chordFromEvent(press({ key: "F4" }))).toBe("F4");
  expect(chordFromEvent(press({ key: "e", code: "KeyE" }))).toBeNull();
  expect(chordFromEvent(press({ key: "Control", ctrlKey: true }))).toBeNull();
  expect(
    chordFromEvent(press({ key: "Enter", ctrlKey: true, code: "Enter" })),
  ).toBeNull();
});
