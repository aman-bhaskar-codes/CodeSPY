import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import { foldEvents } from "../state/reduceAgentEvent";
import type { MessageView } from "../state/viewModel";
import { MessageItem } from "./cards";

afterEach(cleanup);

const view = foldEvents("10000000-0000-4000-8000-0000000000a2", []);

function user(text: string): MessageView {
  return { role: "user", text, claimIds: [], completed: true } as never;
}

describe("a long request", () => {
  it("shows its start with a control to read the rest", async () => {
    const text = "Build a tracker. " + "More detail. ".repeat(60) + "THE END";
    render(<MessageItem message={user(text)} view={view} />);
    const article = screen.getByRole("article", { name: "You said" });
    expect(article).not.toHaveTextContent("THE END");
    const more = screen.getByRole("button", { name: "Show more" });
    expect(more).toHaveAttribute("aria-expanded", "false");
    await userEvent.setup().click(more);
    expect(article).toHaveTextContent("THE END");
    expect(screen.getByRole("button", { name: "Show less" })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
  });

  it("is shown whole, with no control, when it is short", () => {
    render(<MessageItem message={user("Fix the test")} view={view} />);
    expect(screen.getByText("Fix the test")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });
});
