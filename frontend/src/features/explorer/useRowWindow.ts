import { useCallback, useEffect, useRef, useState } from "react";

export const ROW_HEIGHT = 22;
/** Below this many rows everything is rendered: windowing is only worth its cost for long lists. */
export const WINDOW_FROM = 200;
const OVERSCAN = 10;

function scrollParent(el: HTMLElement): HTMLElement | null {
  for (let node = el.parentElement; node; node = node.parentElement) {
    const overflow = getComputedStyle(node).overflowY;
    if (overflow === "auto" || overflow === "scroll") return node;
  }
  return null;
}

/**
 * Which rows of a long, fixed-height list to put in the page: the ones in view plus a margin. The list scrolls
 * inside its nearest scrolling ancestor (the explorer side bar), so the window is measured against that.
 */
export function useRowWindow(
  listRef: { current: HTMLElement | null },
  count: number,
) {
  const hasRows = count > 0;
  const [view, setView] = useState({ top: 0, height: 0 });
  const parentRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const list = listRef.current;
    const parent = list ? scrollParent(list) : null;
    parentRef.current = parent;
    if (!list || !parent) return;
    const measure = () => {
      const offset =
        list.getBoundingClientRect().top -
        parent.getBoundingClientRect().top +
        parent.scrollTop;
      setView({ top: parent.scrollTop - offset, height: parent.clientHeight });
    };
    parent.addEventListener("scroll", measure, { passive: true });
    // The observer reports the first size too, so the initial window needs no synchronous measure here.
    const observer =
      typeof ResizeObserver === "undefined"
        ? null
        : new ResizeObserver(measure);
    observer?.observe(parent);
    observer?.observe(list);
    return () => {
      parent.removeEventListener("scroll", measure);
      observer?.disconnect();
    };
  }, [listRef, hasRows]);

  const windowed = count > WINDOW_FROM && view.height > 0;
  const start = windowed
    ? Math.max(0, Math.floor(view.top / ROW_HEIGHT) - OVERSCAN)
    : 0;
  const end = windowed
    ? Math.min(
        count,
        Math.ceil((view.top + view.height) / ROW_HEIGHT) + OVERSCAN,
      )
    : count;

  /** Scroll so the row is in view (does nothing when the list is not windowed). */
  const reveal = useCallback(
    (index: number) => {
      const parent = parentRef.current;
      const list = listRef.current;
      if (!parent || !list) return;
      const offset =
        list.getBoundingClientRect().top -
        parent.getBoundingClientRect().top +
        parent.scrollTop;
      const rowTop = offset + index * ROW_HEIGHT;
      if (rowTop < parent.scrollTop) parent.scrollTop = rowTop;
      else if (rowTop + ROW_HEIGHT > parent.scrollTop + parent.clientHeight)
        parent.scrollTop = rowTop + ROW_HEIGHT - parent.clientHeight;
    },
    [listRef],
  );

  return {
    windowed,
    start,
    end,
    before: start * ROW_HEIGHT,
    after: (count - end) * ROW_HEIGHT,
    reveal,
  };
}
