import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useImperativeHandle, useState } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { TerminalHandle } from "./TerminalView";

const handles = new Map<string, { kill: () => void; clear: () => void }>();
const callbacks = new Map<
  string,
  { onExit: (e: unknown) => void; onProblem: (p: string) => void }
>();
let selected = "";

vi.mock("./TerminalView", () => ({
  default: function FakeTerminalView(props: {
    label: string;
    ref?: React.Ref<TerminalHandle>;
    onExit: (e: unknown) => void;
    onProblem: (p: string) => void;
  }) {
    const [handle] = useState(() => ({
      kill: vi.fn(),
      clear: vi.fn(),
      focus: () => {},
      selection: () => selected,
    }));
    handles.set(props.label, handle);
    callbacks.set(props.label, props);
    useImperativeHandle(props.ref, () => handle, [handle]);
    return <div role="region" aria-label={props.label} />;
  },
}));

import { TerminalPanel } from "./TerminalPanel";

beforeEach(() => {
  handles.clear();
  callbacks.clear();
  selected = "";
});
afterEach(cleanup);

it("opens terminals as tabs, up to the server's limit, and shows who owns them", async () => {
  render(<TerminalPanel sessionId="s" />);
  fireEvent.click(screen.getByRole("button", { name: "New terminal" }));
  fireEvent.click(screen.getByRole("button", { name: "New terminal" }));
  expect(await screen.findAllByRole("tab")).toHaveLength(2);
  expect(screen.getByText("Owner: you")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "New terminal" }));
  expect(screen.getByRole("status")).toHaveTextContent("2 terminals");
  expect(screen.getAllByRole("tab")).toHaveLength(2);
});

it("kills a running shell, and an ended one says how it ended and can be closed", async () => {
  render(<TerminalPanel sessionId="s" />);
  fireEvent.click(screen.getByRole("button", { name: "New terminal" }));
  await screen.findByRole("region", { name: "Terminal 1" });
  fireEvent.click(screen.getByRole("button", { name: "Kill" }));
  expect(handles.get("Terminal 1")!.kill).toHaveBeenCalled();
  callbacks.get("Terminal 1")!.onExit({ code: 3, endedBy: null });
  expect(
    await screen.findByText("Ended with exit status 3."),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("tab", { name: /Terminal 1 \(ended\)/ }),
  ).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "Kill" }),
  ).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Close tab" }));
  expect(screen.queryByRole("tab")).not.toBeInTheDocument();
});

it("explains a shell ended by a limit and a connection problem", async () => {
  render(<TerminalPanel sessionId="s" />);
  fireEvent.click(screen.getByRole("button", { name: "New terminal" }));
  await screen.findByRole("region", { name: "Terminal 1" });
  callbacks.get("Terminal 1")!.onExit({ code: null, endedBy: "idle" });
  expect(await screen.findByText(/idle for too long/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "New terminal" }));
  await screen.findByRole("region", { name: "Terminal 2" });
  callbacks
    .get("Terminal 2")!
    .onProblem("The connection to the terminal was lost.");
  expect(
    await screen.findByText(/connection to the terminal was lost/),
  ).toBeInTheDocument();
});

it("clears, and copies only when something is selected", async () => {
  const write = vi.fn().mockResolvedValue(undefined);
  Object.assign(navigator, { clipboard: { writeText: write } });
  render(<TerminalPanel sessionId="s" />);
  fireEvent.click(screen.getByRole("button", { name: "New terminal" }));
  await screen.findByRole("region", { name: "Terminal 1" });
  fireEvent.click(screen.getByRole("button", { name: "Clear" }));
  expect(handles.get("Terminal 1")!.clear).toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Copy selection" }));
  expect(
    await screen.findByText("Select some terminal text first."),
  ).toBeInTheDocument();
  selected = "ls -la";
  fireEvent.click(screen.getByRole("button", { name: "Copy selection" }));
  expect(await screen.findByText("Copied.")).toBeInTheDocument();
  expect(write).toHaveBeenCalledWith("ls -la");
});
