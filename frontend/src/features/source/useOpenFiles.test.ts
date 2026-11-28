import { beforeEach, expect, it } from "vitest";
import { focusedFileId, useOpenFiles } from "./useOpenFiles";

const a = { fileId: "a", path: "a.py" };
const b = { fileId: "b", path: "b.py" };
const c = { fileId: "c", path: "c.py" };
const s = () => useOpenFiles.getState();

beforeEach(() => s().reset());

it("splits to show the active file on the right and opens new files in the focused group", () => {
  s().open(a);
  s().open(b);
  s().toggleSplit();
  expect(s()).toMatchObject({ activeId: "b", splitId: "b", focus: 1 });
  s().open(c);
  expect(s()).toMatchObject({ activeId: "b", splitId: "c" });
  s().setFocus(0);
  s().open(a);
  expect(s()).toMatchObject({ activeId: "a", splitId: "c" });
  expect(focusedFileId(s())).toBe("a");
});

it("closes the split with the toggle, and when its file is the last one", () => {
  s().open(a);
  s().toggleSplit();
  s().toggleSplit();
  expect(s()).toMatchObject({ splitId: null, focus: 0 });
  s().toggleSplit();
  s().close("a");
  expect(s()).toMatchObject({
    files: [],
    activeId: null,
    splitId: null,
    focus: 0,
  });
});

it("closing the right group's file moves it to a neighbour; closing the left's keeps the split", () => {
  s().open(a);
  s().open(b);
  s().open(c);
  s().openInSplit("b");
  s().close("b");
  expect(s().splitId).toBe("c");
  s().close("c");
  expect(s().files.map((f) => f.fileId)).toEqual(["a"]);
  expect(s().activeId).toBe("a");
  expect(s().splitId).toBe("a");
});

it("moves a tab to another's place and ignores unknown ids", () => {
  s().open(a);
  s().open(b);
  s().open(c);
  s().move("c", "a");
  expect(s().files.map((f) => f.fileId)).toEqual(["c", "a", "b"]);
  s().move("zzz", "a");
  expect(s().files.map((f) => f.fileId)).toEqual(["c", "a", "b"]);
});

it("will not focus the right group when there is no split", () => {
  s().open(a);
  s().setFocus(1);
  expect(s().focus).toBe(0);
});
