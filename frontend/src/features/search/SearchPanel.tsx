import { useId, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { api } from "../../api/client";
import { Button } from "../../ui/Button";
import { InlineNotice } from "../../ui/InlineNotice";
import { useOpenFiles } from "../source/useOpenFiles";
import styles from "./SearchPanel.module.css";

export const SEARCH_INPUT_ID = "search-query";

type Mode = "exact" | "lexical";

interface Props {
  repositoryId: string;
  snapshotId: string;
  csrf: string;
}

/**
 * Find in files: the repository's exact or lexical search over the indexed snapshot. Each hit opens
 * its file at the matching line. Needs the snapshot's search index; says so when there is none.
 */
export function SearchPanel({ repositoryId, snapshotId, csrf }: Props) {
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<Mode>("lexical");
  const ids = useId();
  const openFile = useOpenFiles((s) => s.open);
  const search = useMutation({
    mutationFn: (q: string) =>
      (mode === "exact" ? api.searchExact : api.searchLexical)(
        repositoryId,
        snapshotId,
        q,
        50,
        csrf,
      ),
  });
  const data = search.data;
  const hits = data?.hits ?? [];
  const unavailable =
    data !== undefined && data.lexical_availability === "index_unavailable";
  return (
    <section aria-label="Search" className={styles.search}>
      <form
        className={styles.form}
        onSubmit={(event) => {
          event.preventDefault();
          if (query.trim()) search.mutate(query.trim());
        }}
      >
        <input
          id={SEARCH_INPUT_ID}
          type="search"
          aria-label="Find in files"
          placeholder="Find in files"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
        <select
          aria-label="Search type"
          value={mode}
          onChange={(event) => setMode(event.target.value as Mode)}
        >
          <option value="lexical">Words</option>
          <option value="exact">Exact text</option>
        </select>
        <Button
          type="submit"
          pending={search.isPending}
          disabled={!query.trim()}
        >
          Search
        </Button>
      </form>
      {search.isError && (
        <InlineNotice tone="danger">
          Search failed: {(search.error as Error).message}
        </InlineNotice>
      )}
      {unavailable && (
        <InlineNotice tone="info">
          This snapshot has no search index yet. Build one from the Search &
          memory view.
        </InlineNotice>
      )}
      {data && !unavailable && (
        <p role="status" className={styles.count}>
          {hits.length === 0
            ? "No matches."
            : `${hits.length} ${hits.length === 1 ? "match" : "matches"}${
                (data.omitted_count ?? 0) > 0
                  ? `; ${data.omitted_count} more not shown`
                  : ""
              }.`}
        </p>
      )}
      {hits.length > 0 && (
        <ul aria-labelledby={`${ids}-label`} className={styles.hits}>
          <li id={`${ids}-label`} hidden>
            Matches
          </li>
          {hits.map((hit) => (
            <li key={hit.chunk_id}>
              <button
                type="button"
                className={styles.hit}
                onClick={() => {
                  openFile(
                    { fileId: hit.file_id, path: hit.file_path },
                    hit.start_line,
                  );
                  window.location.assign("#source-title");
                }}
              >
                <span className={styles.where}>
                  {hit.file_path}:{hit.start_line}
                </span>
                <code className={styles.snippet}>
                  {hit.snippet.slice(0, 200)}
                </code>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
