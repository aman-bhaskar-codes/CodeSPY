import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { ratio } from "./contrast";
import {
  fileIconTheme,
  fileSvg,
  GENERIC_FILE,
  FOLDER,
  FOLDER_OPEN,
  KINDS,
} from "./fileIcons";
import { DARK, LIGHT, HIGH_CONTRAST } from "./palette";

const root = join(process.cwd(), "src/vscode/theme");
const read = (rel: string) => readFileSync(join(root, rel), "utf8");

describe("file icon theme", () => {
  it("the checked-in theme and SVGs are what the table generates (run `npm run build:icons:files`)", () => {
    expect(JSON.parse(read("file-icon-theme.json"))).toEqual(fileIconTheme());
    expect(read("icons/files/file.svg")).toBe(GENERIC_FILE);
    expect(read("icons/files/folder.svg")).toBe(FOLDER);
    expect(read("icons/files/folder-open.svg")).toBe(FOLDER_OPEN);
    for (const k of KINDS)
      expect(read(`icons/files/${k.id}.svg`)).toBe(fileSvg(k));
  });

  it("every definition has a file, every mapping names a definition, and the fallbacks exist", () => {
    const theme = fileIconTheme();
    for (const [id, def] of Object.entries(theme.iconDefinitions))
      expect(
        existsSync(join(root, def.iconPath.replace("./", ""))),
        `${id}: ${def.iconPath}`,
      ).toBe(true);
    const known = new Set(Object.keys(theme.iconDefinitions));
    for (const map of [
      theme.fileExtensions,
      theme.fileNames,
      theme.languageIds,
    ])
      for (const [key, id] of Object.entries(map))
        expect(known.has(id), `${key} -> ${id}`).toBe(true);
    for (const id of [
      theme.file,
      theme.folder,
      theme.folderExpanded,
      theme.rootFolder,
      theme.rootFolderExpanded,
    ])
      expect(known.has(id)).toBe(true);
  });

  it("covers the languages the analyzers read, the common config and web formats, folders and 40 or more extensions", () => {
    const theme = fileIconTheme();
    for (const ext of [
      "py",
      "js",
      "ts",
      "tsx",
      "go",
      "rs",
      "java",
      "c",
      "cpp",
      "rb",
      "php",
      "swift",
      "json",
      "md",
      "yml",
      "toml",
      "html",
      "css",
      "sh",
      "sql",
      "png",
      "zip",
      "codespy-report",
    ])
      expect(theme.fileExtensions[ext], ext).toBeTruthy();
    for (const name of [
      "Dockerfile",
      "Makefile",
      "package-lock.json",
      ".gitignore",
      "LICENSE",
    ])
      expect(theme.fileNames[name], name).toBeTruthy();
    expect(Object.keys(theme.fileExtensions).length).toBeGreaterThanOrEqual(40);
  });

  it("each SVG is a 16-pixel, single-document, script-free image", () => {
    for (const k of KINDS) {
      const svg = fileSvg(k);
      expect(
        svg.startsWith(
          '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16"',
        ),
      ).toBe(true);
      expect(svg).not.toMatch(/<script|onload|href=|<image|<foreignObject/i);
      expect(svg.match(/<svg/g)).toHaveLength(1);
    }
  });

  it("the type is not carried by colour alone: kinds that share an accent differ in shape or in more than the accent", () => {
    const byAccent = new Map<string, string[]>();
    for (const k of KINDS)
      byAccent.set(k.accent, [...(byAccent.get(k.accent) ?? []), k.id]);
    for (const [, ids] of byAccent) {
      const kinds = ids.map((id) => KINDS.find((k) => k.id === id)!);
      const motifs = new Set(kinds.map((k) => k.motif));
      expect(motifs.size, `same accent and shape: ${ids.join(", ")}`).toBe(
        kinds.length,
      );
    }
  });

  it("accents read against the side bar of both the dark and the light theme (3:1 for graphics)", () => {
    const failures: string[] = [];
    for (const k of KINDS)
      for (const p of [DARK, LIGHT, HIGH_CONTRAST]) {
        const got = ratio(k.accent, p.panel);
        if (got < 3)
          failures.push(`${k.id} ${k.accent} on ${p.name}: ${got.toFixed(2)}`);
      }
    expect(failures).toEqual([]);
  });
});
