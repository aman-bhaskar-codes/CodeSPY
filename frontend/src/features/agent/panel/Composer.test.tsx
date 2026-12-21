import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Composer } from "./Composer";

afterEach(cleanup);

async function send(stack: string | null, text: string) {
  const onSend = vi.fn().mockResolvedValue(undefined);
  render(
    <Composer
      closedReason={null}
      running={false}
      buildPreviewAvailable
      onSend={onSend}
      onStop={() => undefined}
    />,
  );
  const user = userEvent.setup();
  if (stack !== null) {
    await user.click(
      screen.getByRole("checkbox", { name: "Build and preview" }),
    );
    await user.selectOptions(
      screen.getByRole("combobox", { name: "Project stack" }),
      stack,
    );
  }
  await user.type(
    screen.getByRole("textbox", { name: "Message the agent" }),
    text,
  );
  await user.click(screen.getByRole("button", { name: "Send" }));
  return onSend;
}

describe("the project stack", () => {
  it.each([
    ["static", "/build-preview Make a page"],
    ["full-stack", "/build-full-stack Make a page"],
    ["react", "/build-react Make a page"],
  ])("%s sends the prefix the server reads", async (stack, expected) => {
    expect(await send(stack, "Make a page")).toHaveBeenCalledWith(expected);
  });

  it("offers React among the choices", async () => {
    render(
      <Composer
        closedReason={null}
        running={false}
        buildPreviewAvailable
        onSend={vi.fn()}
        onStop={() => undefined}
      />,
    );
    await userEvent
      .setup()
      .click(screen.getByRole("checkbox", { name: "Build and preview" }));
    const options = screen
      .getAllByRole("option")
      .map((option) => option.textContent);
    expect(options).toEqual(["Static", "Full stack", "React"]);
  });

  it("sends a plain message when Build and preview is off", async () => {
    expect(await send(null, "Explain this")).toHaveBeenCalledWith(
      "Explain this",
    );
  });
});
