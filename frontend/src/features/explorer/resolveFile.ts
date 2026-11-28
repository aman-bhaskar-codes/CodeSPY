import type { QueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { MAX_PAGES } from "./useInventoryFiles";

interface Page {
  items: { id: string; path: string }[];
  next_cursor?: string | null;
}

/**
 * The snapshot file at a path, or null. Looks in what the explorer has already loaded, then pages through
 * the inventory (up to the same cap as the explorer).
 */
export async function resolveFileByPath(
  queryClient: QueryClient,
  repositoryId: string,
  snapshotId: string,
  path: string,
): Promise<{ fileId: string; path: string } | null> {
  const cached = queryClient.getQueryData<{ pages: Page[] }>([
    "explorer-inventory",
    repositoryId,
    snapshotId,
  ]);
  for (const page of cached?.pages ?? []) {
    const hit = page.items.find((i) => i.path === path);
    if (hit) return { fileId: hit.id, path: hit.path };
  }
  let cursor: string | null = null;
  for (let n = 0; n < MAX_PAGES; n++) {
    const page: Page = await api.inventory(
      snapshotId,
      cursor,
      undefined,
      repositoryId,
    );
    const hit = page.items.find((i) => i.path === path);
    if (hit) return { fileId: hit.id, path: hit.path };
    if (!page.next_cursor) return null;
    cursor = page.next_cursor;
  }
  return null;
}
