import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { QuickOpen } from "../features/explorer/QuickOpen";
import { SymbolPicker } from "../features/source/SymbolPicker";
import { useOpenFiles } from "../features/source/useOpenFiles";
import { rankItems } from "./Picker";

const entry = (id: string, path: string) => ({
  id,
  path,
  eligible: true,
  exclusion_reason: null,
  language: null,
  size_bytes: 1,
  sha256: "a".repeat(64),
});

function wrap(node: React.ReactNode) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>{node}</QueryClientProvider>,
  );
}

beforeEach(() => useOpenFiles.getState().reset());
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  window.history.replaceState({}, "", "/");
});

it("ranks a name match above a path-only match", () => {
  const items = [
    { id: "1", title: "util.py", detail: "app/auth" },
    { id: "2", title: "auth.py", detail: "app" },
  ];
  expect(rankItems(items, "auth").map((i) => i.id)).toEqual(["2", "1"]);
  expect(rankItems(items, "zzz")).toEqual([]);
});

it("Go to file loads every page, filters, and opens the chosen file", async () => {
  vi.spyOn(api, "inventory").mockImplementation(async (_s, cursor) =>
    cursor
      ? ({
          items: [entry("f2", "backend/app/auth.py")],
          next_cursor: null,
        } as never)
      : ({ items: [entry("f1", "README.md")], next_cursor: "c1" } as never),
  );
  const onClose = vi.fn();
  wrap(<QuickOpen open repositoryId="r" snapshotId="s" onClose={onClose} />);
  const box = await screen.findByRole("combobox", { name: "Go to file" });
  expect(
    await screen.findByRole("option", { name: /auth\.py/ }),
  ).toBeInTheDocument();
  fireEvent.change(box, { target: { value: "auth" } });
  expect(screen.getAllByRole("option")).toHaveLength(1);
  fireEvent.keyDown(box, { key: "Enter" });
  expect(useOpenFiles.getState().activeId).toBe("f2");
  expect(window.location.hash).toBe("#source-title");
  expect(onClose).toHaveBeenCalled();
});

it("Go to symbol lists the open file's symbols and reveals the chosen line", async () => {
  useOpenFiles.getState().open({ fileId: "f1", path: "app.py" });
  const spy = vi.spyOn(api, "astFileFacts").mockResolvedValue({
    symbols: [
      {
        name: "load",
        qualified_name: "app.load",
        kind: "function",
        container: null,
        range: { start_line: 3 },
      },
      {
        name: "Store",
        qualified_name: "app.Store",
        kind: "class",
        container: null,
        range: { start_line: 10 },
      },
    ],
  } as never);
  wrap(
    <SymbolPicker open repositoryId="r" snapshotId="s" onClose={() => {}} />,
  );
  const box = await screen.findByRole("combobox", { name: "Go to symbol" });
  await screen.findByRole("option", { name: /Store/ });
  fireEvent.change(box, { target: { value: "sto" } });
  fireEvent.keyDown(box, { key: "Enter" });
  expect(spy.mock.calls[0]?.slice(0, 3)).toEqual(["r", "s", "f1"]);
  expect(useOpenFiles.getState().reveal).toMatchObject({
    fileId: "f1",
    line: 10,
  });
});

it("Go to symbol says so when the file has no structural analysis", async () => {
  useOpenFiles.getState().open({ fileId: "f1", path: "app.py" });
  vi.spyOn(api, "astFileFacts").mockRejectedValue(new Error("not found"));
  wrap(
    <SymbolPicker open repositoryId="r" snapshotId="s" onClose={() => {}} />,
  );
  expect(
    await screen.findByText(/No structural analysis for this file yet/),
  ).toBeInTheDocument();
});
