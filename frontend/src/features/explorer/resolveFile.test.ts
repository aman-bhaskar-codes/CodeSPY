import { QueryClient } from "@tanstack/react-query";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../api/client";
import { resolveFileByPath } from "./resolveFile";

afterEach(() => vi.restoreAllMocks());
const page = (paths: string[], next: string | null) =>
  ({
    items: paths.map((p) => ({ id: `id:${p}`, path: p })),
    next_cursor: next,
  }) as never;

it("uses the explorer's loaded pages first", async () => {
  const client = new QueryClient();
  client.setQueryData(["explorer-inventory", "r", "s"], {
    pages: [page(["a.py"], null)],
  });
  const spy = vi.spyOn(api, "inventory");
  expect(await resolveFileByPath(client, "r", "s", "a.py")).toEqual({
    fileId: "id:a.py",
    path: "a.py",
  });
  expect(spy).not.toHaveBeenCalled();
});

it("pages through the inventory, and returns null when the path is not there", async () => {
  vi.spyOn(api, "inventory").mockImplementation(async (_s, cursor) =>
    cursor ? page(["z.py"], null) : page(["a.py"], "c1"),
  );
  const client = new QueryClient();
  expect(await resolveFileByPath(client, "r", "s", "z.py")).toEqual({
    fileId: "id:z.py",
    path: "z.py",
  });
  expect(await resolveFileByPath(client, "r", "s", "nope.py")).toBeNull();
});
