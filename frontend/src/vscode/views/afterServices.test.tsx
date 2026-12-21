import { render, screen, act } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { AfterServices } from "./afterServices";

describe("AfterServices", () => {
  it("renders its children only after the workbench services answer", async () => {
    let resolve!: () => void;
    const whenReady = () => new Promise<void>((r) => (resolve = r));
    const Child = vi.fn(() => <p>agent</p>);
    render(
      <AfterServices whenReady={whenReady}>
        <Child />
      </AfterServices>,
    );
    expect(Child).not.toHaveBeenCalled();
    await act(async () => resolve());
    expect(screen.getByText("agent")).toBeTruthy();
  });
});
