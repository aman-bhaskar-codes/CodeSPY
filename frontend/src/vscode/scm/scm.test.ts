import { describe, expect, it } from "vitest";
import { changeRows, debounced } from "./changes";
import { createRevisionHub } from "../providers/revisionHub";

describe("source control rows", () => {
  it("orders modified, added, deleted, each by path, with labels and tooltips", () => {
    const rows = changeRows([
      { path: "z/new.py", status: "A" },
      { path: "src/gone.py", status: "D" },
      { path: "src/b.py", status: "M" },
      { path: "src/a.py", status: "M" },
    ]);
    expect(rows.map((r) => `${r.kind}:${r.path}`)).toEqual([
      "modified:src/a.py",
      "modified:src/b.py",
      "added:z/new.py",
      "deleted:src/gone.py",
    ]);
    expect(rows[2].label).toBe("new.py");
    expect(rows[3].tooltip).toBe("Deleted since the session started");
  });
});

describe("refresh timing", () => {
  it("runs once after a burst", () => {
    const timers: (() => void)[] = [];
    let runs = 0;
    const soon = debounced(
      () => runs++,
      100,
      (fn) => (timers.push(fn), timers.length),
      (h) => {
        timers[(h as number) - 1] = () => {};
      },
    );
    soon();
    soon();
    soon();
    timers.forEach((t) => t());
    expect(runs).toBe(1);
  });
});

describe("revision hub", () => {
  it("opens one stream for many listeners and closes it with the last one", () => {
    let opened = 0;
    let closed = 0;
    let push: (paths: readonly string[]) => void = () => {};
    const hub = createRevisionHub((cb) => {
      opened++;
      push = cb;
      return () => closed++;
    });
    const a: string[][] = [];
    const b: string[][] = [];
    const stopA = hub((p) => a.push([...p]));
    const stopB = hub((p) => b.push([...p]));
    push(["x.py"]);
    expect(opened).toBe(1);
    expect(a).toEqual([["x.py"]]);
    expect(b).toEqual([["x.py"]]);
    stopA();
    expect(closed).toBe(0);
    stopB();
    expect(closed).toBe(1);
    hub(() => {});
    expect(opened).toBe(2);
  });
});
