import { useEffect, useMemo } from "react";
import { useInfiniteQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import type { TreeFile } from "./tree";

/** 2,000 files: beyond this the tree and the pickers say so instead of paging forever. */
export const MAX_PAGES = 40;

/** The snapshot's file list, one query shared by the explorer and the file picker. */
export function useInventoryFiles(
  repositoryId: string,
  snapshotId: string,
  { loadAll = false }: { loadAll?: boolean } = {},
) {
  const query = useInfiniteQuery({
    queryKey: ["explorer-inventory", repositoryId, snapshotId],
    queryFn: ({ pageParam, signal }) =>
      api.inventory(snapshotId, pageParam, signal, repositoryId),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    maxPages: MAX_PAGES,
  });
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = query;
  const pages = query.data?.pages.length ?? 0;
  useEffect(() => {
    if (loadAll && hasNextPage && !isFetchingNextPage && pages < MAX_PAGES)
      void fetchNextPage();
  }, [loadAll, hasNextPage, isFetchingNextPage, fetchNextPage, pages]);
  const files: TreeFile[] = useMemo(
    () =>
      (query.data?.pages ?? []).flatMap((p) =>
        p.items.map((i) => ({ id: i.id, path: i.path, eligible: i.eligible })),
      ),
    [query.data],
  );
  return { query, files, capped: pages >= MAX_PAGES && !!hasNextPage };
}
