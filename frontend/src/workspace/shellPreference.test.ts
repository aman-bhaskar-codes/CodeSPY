import { describe, expect, it } from "vitest";
import { readShell, SHELL_KEY } from "./shellPreference";

function memory(initial: Record<string, string> = {}) {
  const data = { ...initial };
  return {
    data,
    getItem: (k: string) => data[k] ?? null,
    setItem: (k: string, v: string) => {
      data[k] = v;
    },
  };
}

describe("shell preference", () => {
  it("defaults to the workbench", () => {
    expect(readShell("", memory())).toBe("vscode");
  });
  it("lets a person choose the classic shell, and remembers it", () => {
    const store = memory();
    expect(readShell("?shell=classic", store)).toBe("classic");
    expect(readShell("", store)).toBe("classic");
  });
  it("takes the address, and remembers it", () => {
    const store = memory();
    expect(readShell("?shell=vscode", store)).toBe("vscode");
    expect(store.data[SHELL_KEY]).toBe("vscode");
    expect(readShell("", store)).toBe("vscode");
  });
  it("ignores anything it does not know", () => {
    expect(readShell("?shell=other", memory({ [SHELL_KEY]: "nope" }))).toBe(
      "vscode",
    );
  });
  it("survives storage that throws", () => {
    const broken = {
      getItem() {
        throw new Error("blocked");
      },
      setItem() {
        throw new Error("blocked");
      },
    };
    expect(readShell("?shell=vscode", broken)).toBe("vscode");
    expect(readShell("?shell=classic", broken)).toBe("classic");
    expect(readShell("", broken)).toBe("vscode");
  });
});
