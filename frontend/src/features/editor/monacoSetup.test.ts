import { expect, it } from "vitest";
import { toHex } from "./monacoSetup";

it("turns every way a token may be written into the long hex Monaco accepts", () => {
  expect(toHex("#ccc", "#000000")).toBe("#cccccc");
  expect(toHex("#1e1e1e", "#000000")).toBe("#1e1e1e");
  expect(toHex("#abcd", "#000000")).toBe("#aabbccdd");
  expect(toHex("#11223344", "#000000")).toBe("#11223344");
  expect(toHex("rgb(30, 30, 30)", "#000000")).toBe("#1e1e1e");
  expect(toHex("rgba(255 0 128 / 0.5)", "#000000")).toBe("#ff0080");
});

it("falls back when the value is not a colour", () => {
  expect(toHex("", "#123456")).toBe("#123456");
  expect(toHex("not-a-colour", "#123456")).toBe("#123456");
});
