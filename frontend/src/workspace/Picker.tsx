import * as Dialog from "@radix-ui/react-dialog";
import { useId, useMemo, useState, type ReactNode } from "react";
import { fuzzyScore } from "./commands";
import styles from "./CommandPalette.module.css";

export interface PickerItem {
  id: string;
  title: string;
  /** Shown after the title in a quieter style (a folder, a kind). */
  detail?: string;
  /** What the query is matched against, after the title. */
  keywords?: string;
}

interface Props {
  open: boolean;
  /** Names the dialog and the box: "Go to file". */
  label: string;
  placeholder: string;
  items: readonly PickerItem[];
  /** A note under the list: loading, truncated, or why it is empty. */
  status?: ReactNode;
  emptyText: string;
  onPick: (id: string) => void;
  onClose: () => void;
}

const MAX_SHOWN = 100;

/** Best matches first; the title counts for more than the rest. */
export function rankItems(
  items: readonly PickerItem[],
  query: string,
): PickerItem[] {
  if (!query.trim()) return items.slice(0, MAX_SHOWN);
  const scored: { item: PickerItem; score: number; at: number }[] = [];
  items.forEach((item, at) => {
    const inTitle = fuzzyScore(query, item.title);
    const inAll = fuzzyScore(
      query,
      `${item.title} ${item.detail ?? ""} ${item.keywords ?? ""}`,
    );
    if (inTitle === null && inAll === null) return;
    scored.push({
      item,
      score: (inTitle === null ? 0 : inTitle + 10) + (inAll ?? 0),
      at,
    });
  });
  scored.sort((a, b) => b.score - a.score || a.at - b.at);
  return scored.slice(0, MAX_SHOWN).map((s) => s.item);
}

export function Picker(props: Props) {
  return (
    <Dialog.Root
      open={props.open}
      onOpenChange={(next) => !next && props.onClose()}
    >
      <Dialog.Portal>
        <Dialog.Overlay className={styles.overlay} />
        <Dialog.Content
          className={styles.content}
          aria-describedby={undefined}
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            document.getElementById("workspace-content")?.focus();
          }}
        >
          <Dialog.Title className={styles.title}>{props.label}</Dialog.Title>
          <PickerBody {...props} />
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function PickerBody({
  label,
  placeholder,
  items,
  status,
  emptyText,
  onPick,
  onClose,
}: Props) {
  const ids = useId();
  const [query, setQuery] = useState("");
  const [index, setIndex] = useState(0);
  const results = useMemo(() => rankItems(items, query), [items, query]);
  const current = results[Math.min(index, results.length - 1)];
  function pick(item: PickerItem | undefined) {
    if (!item) return;
    onClose();
    onPick(item.id);
  }
  return (
    <>
      <input
        autoFocus
        role="combobox"
        aria-label={label}
        aria-expanded="true"
        aria-controls={`${ids}-list`}
        aria-autocomplete="list"
        aria-activedescendant={current ? `${ids}-${current.id}` : undefined}
        placeholder={placeholder}
        value={query}
        className={styles.input}
        onChange={(event) => {
          setQuery(event.target.value);
          setIndex(0);
        }}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown")
            setIndex(Math.min(results.length - 1, index + 1));
          else if (event.key === "ArrowUp") setIndex(Math.max(0, index - 1));
          else if (event.key === "Home") setIndex(0);
          else if (event.key === "End")
            setIndex(Math.max(0, results.length - 1));
          else if (event.key === "Enter") pick(current);
          else return;
          event.preventDefault();
        }}
      />
      <ul
        id={`${ids}-list`}
        role="listbox"
        aria-label={`${label} results`}
        className={styles.list}
      >
        {results.map((item) => (
          <li
            key={item.id}
            id={`${ids}-${item.id}`}
            role="option"
            aria-selected={item === current}
            className={styles.option}
            onMouseMove={() => setIndex(results.indexOf(item))}
            onClick={() => pick(item)}
          >
            <span>{item.title}</span>
            {item.detail && <span className="muted">{item.detail}</span>}
          </li>
        ))}
        {results.length === 0 && (
          <li role="presentation" className={styles.empty}>
            {emptyText}
          </li>
        )}
      </ul>
      <p className={styles.live} role="status">
        {results.length} {results.length === 1 ? "result" : "results"}
        {status ? ` · ${typeof status === "string" ? status : ""}` : ""}
      </p>
    </>
  );
}
