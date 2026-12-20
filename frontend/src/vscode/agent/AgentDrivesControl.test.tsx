import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

afterEach(cleanup);
import { AgentDrivesControl } from "./AgentDrivesControl";

function setup(initial = false) {
  const commands = {
    setTakeOver: vi.fn().mockResolvedValue(undefined),
    interrupt: vi.fn().mockResolvedValue(undefined),
  };
  const onChange = vi.fn();
  render(
    <AgentDrivesControl
      sessionId="s1"
      commands={commands}
      read={async () => initial}
      onChange={onChange}
    />,
  );
  return { commands, onChange };
}

describe("AgentDrivesControl", () => {
  it("turns on and says what that means", async () => {
    const { commands, onChange } = setup();
    await userEvent.click(screen.getByRole("switch", { name: "Agent drives" }));
    expect(commands.setTakeOver).toHaveBeenCalledWith("s1", true);
    expect(await screen.findByRole("status")).toHaveTextContent(
      "without asking",
    );
    expect(onChange).toHaveBeenLastCalledWith(true);
  });

  it("starts from the server's value", async () => {
    setup(true);
    expect(
      await screen.findByRole("button", { name: "Stop" }),
    ).toBeInTheDocument();
  });

  it("Stop interrupts and turns the switch off", async () => {
    const { commands, onChange } = setup(true);
    await userEvent.click(await screen.findByRole("button", { name: "Stop" }));
    expect(commands.interrupt).toHaveBeenCalledWith("s1");
    expect(commands.setTakeOver).toHaveBeenCalledWith("s1", false);
    await waitFor(() => expect(onChange).toHaveBeenLastCalledWith(false));
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
  });

  it("stays off and explains when the server refuses", async () => {
    const { commands } = setup();
    commands.setTakeOver.mockRejectedValue(new Error("busy"));
    await userEvent.click(screen.getByRole("switch", { name: "Agent drives" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("between turns");
    expect(screen.getByRole("switch")).not.toBeChecked();
  });
});
