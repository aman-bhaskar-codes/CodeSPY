import { useCallback, useState, type CSSProperties, type UIEvent } from "react";

export interface WindowedRows {
  /** First row to render and one past the last. */
  start: number;
  end: number;
  /** Heights of the blank rows that stand in for what is not rendered. */
  padTop: number;
  padBottom: number;
  /** Spread onto the scrolling element. */
  scroll: {
    onScroll: (event: UIEvent<HTMLElement>) => void;
    style: CSSProperties;
  };
}

/**
 * Renders only the rows near the viewport of a fixed-height scroller, for tables of thousands of
 * equal-height rows. Before the first scroll the first screenful is rendered, so the table is
 * correct without layout (tests, server rendering). No dependency: rows have one fixed height.
 */
export function useWindowedRows(
  total: number,
  { rowHeight = 28, height = 420, overscan = 8 } = {},
): WindowedRows {
  const [top, setTop] = useState(0);
  const onScroll = useCallback(
    (event: UIEvent<HTMLElement>) => setTop(event.currentTarget.scrollTop),
    [],
  );
  const first = Math.min(
    Math.max(0, Math.floor(top / rowHeight) - overscan),
    Math.max(0, total - 1),
  );
  const last = Math.min(
    total,
    Math.ceil((top + height) / rowHeight) + overscan,
  );
  return {
    start: first,
    end: Math.max(first, last),
    padTop: first * rowHeight,
    padBottom: Math.max(0, total - Math.max(first, last)) * rowHeight,
    scroll: { onScroll, style: { maxHeight: height, overflow: "auto" } },
  };
}
