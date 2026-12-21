import "@testing-library/jest-dom/vitest";
import { act, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { useWindowedRows } from "./useWindowedRows";

const options = { rowHeight: 10, height: 100, overscan: 2 };

describe("useWindowedRows", () => {
  it("renders the first screenful and stands in for the rest", () => {
    const { result } = renderHook(() => useWindowedRows(1000, options));
    expect(result.current.start).toBe(0);
    expect(result.current.end).toBe(12); // 100/10 rows plus overscan
    expect(result.current.padTop).toBe(0);
    expect(result.current.padBottom).toBe((1000 - 12) * 10);
  });

  it("moves the window with the scroll position and keeps the total height", () => {
    const { result } = renderHook(() => useWindowedRows(1000, options));
    act(() =>
      result.current.scroll.onScroll({
        currentTarget: { scrollTop: 5000 },
      } as never),
    );
    const { start, end, padTop, padBottom } = result.current;
    expect(start).toBe(498);
    expect(end).toBe(512);
    expect(padTop + (end - start) * 10 + padBottom).toBe(10000);
  });

  it("copes with few and no rows", () => {
    expect(
      renderHook(() => useWindowedRows(3, options)).result.current,
    ).toMatchObject({
      start: 0,
      end: 3,
      padBottom: 0,
    });
    expect(
      renderHook(() => useWindowedRows(0, options)).result.current,
    ).toMatchObject({
      start: 0,
      end: 0,
      padTop: 0,
      padBottom: 0,
    });
  });

  it("never renders past the end after the data shrinks", () => {
    const { result, rerender } = renderHook(
      ({ n }) => useWindowedRows(n, options),
      { initialProps: { n: 1000 } },
    );
    act(() =>
      result.current.scroll.onScroll({
        currentTarget: { scrollTop: 9000 },
      } as never),
    );
    rerender({ n: 20 });
    expect(result.current.end).toBeLessThanOrEqual(20);
    expect(result.current.start).toBeLessThanOrEqual(result.current.end);
  });
});
