import { expect, it } from "vitest";
import { languageForPath } from "./languages";

it("maps common extensions and names, and falls back to plain text", () => {
  expect(languageForPath("src/app.py")).toBe("python");
  expect(languageForPath("web/App.TSX")).toBe("typescript");
  expect(languageForPath("a/b/Dockerfile")).toBe("dockerfile");
  expect(languageForPath("pkg/main.go")).toBe("go");
  expect(languageForPath("LICENSE")).toBe("plaintext");
  expect(languageForPath(".gitignore")).toBe("plaintext");
  expect(languageForPath("data.unknownext")).toBe("plaintext");
});
