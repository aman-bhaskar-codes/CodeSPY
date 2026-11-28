import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../../api/client";
import { useOpenFiles } from "../source/useOpenFiles";
import { SearchPanel } from "./SearchPanel";

beforeEach(() => useOpenFiles.getState().reset());
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  window.history.replaceState({}, "", "/");
});

function mount() {
  const client = new QueryClient({
    defaultOptions: { mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <SearchPanel repositoryId="r" snapshotId="s" csrf="tok" />
    </QueryClientProvider>,
  );
}
const hit = {
  chunk_id: "c1",
  file_id: "f1",
  file_path: "app/auth.py",
  start_line: 12,
  snippet: "def login(user):",
};

it("searches and opens a hit at its line", async () => {
  const spy = vi.spyOn(api, "searchLexical").mockResolvedValue({
    hits: [hit],
    lexical_availability: "available",
    omitted_count: 0,
  } as never);
  mount();
  fireEvent.change(screen.getByRole("searchbox", { name: "Find in files" }), {
    target: { value: "login" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Search" }));
  expect(await screen.findByText("1 match.")).toBeInTheDocument();
  expect(spy.mock.calls[0]?.slice(0, 5)).toEqual([
    "r",
    "s",
    "login",
    50,
    "tok",
  ]);
  fireEvent.click(screen.getByRole("button", { name: /app\/auth\.py:12/ }));
  expect(useOpenFiles.getState()).toMatchObject({
    activeId: "f1",
    reveal: { line: 12 },
  });
  expect(window.location.hash).toBe("#source-title");
});

it("uses exact search when asked and says when there is no index or no match", async () => {
  const exact = vi
    .spyOn(api, "searchExact")
    .mockResolvedValue({
      hits: [],
      lexical_availability: "available",
    } as never);
  mount();
  fireEvent.change(screen.getByRole("combobox", { name: "Search type" }), {
    target: { value: "exact" },
  });
  fireEvent.change(screen.getByRole("searchbox", { name: "Find in files" }), {
    target: { value: "zzz" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Search" }));
  expect(await screen.findByText("No matches.")).toBeInTheDocument();
  expect(exact).toHaveBeenCalled();
  cleanup();
  vi.spyOn(api, "searchLexical").mockResolvedValue({
    hits: [],
    lexical_availability: "index_unavailable",
  } as never);
  mount();
  fireEvent.change(screen.getByRole("searchbox", { name: "Find in files" }), {
    target: { value: "x" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Search" }));
  expect(await screen.findByText(/no search index yet/)).toBeInTheDocument();
});

it("reports a failed search", async () => {
  vi.spyOn(api, "searchLexical").mockRejectedValue(new Error("down"));
  mount();
  fireEvent.change(screen.getByRole("searchbox", { name: "Find in files" }), {
    target: { value: "x" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Search" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Search failed: down",
  );
});
