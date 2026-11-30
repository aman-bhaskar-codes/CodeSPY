import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { PAIRS, TOKEN_SCOPES, ratio } from "./contrast";
import {
  colorsFor,
  PALETTES,
  themeFor,
  tokenColorsFor,
  type Palette,
} from "./palette";

const FILES: Record<string, string> = {
  "CodeSPY Dark": "codespy-dark.json",
  "CodeSPY Light": "codespy-light.json",
  "CodeSPY High Contrast": "codespy-hc.json",
};

const onDisk = (p: Palette) =>
  JSON.parse(
    readFileSync(
      join(process.cwd(), "src/vscode/theme", FILES[p.name]),
      "utf8",
    ),
  ) as ReturnType<typeof themeFor>;

/** Colour ids that live in workbench modules the test cannot load, or are CodeSPY's own; the names are VS Code's documented ones. */
const EXTERNAL =
  /^(terminal\.ansi|gitDecoration\.|peekView|editorSuggestWidget\.|editorGutter\.|testing\.|scm\.|symbolIcon\.|statusBar\.debuggingBackground|editor\.wordHighlightBackground|codespy\.)/;

async function registry() {
  const base = "@codingame/monaco-vscode-api/vscode/vs";
  for (const m of [
    "platform/theme/common/colors/baseColors",
    "platform/theme/common/colors/editorColors",
    "platform/theme/common/colors/inputColors",
    "platform/theme/common/colors/listColors",
    "platform/theme/common/colors/menuColors",
    "platform/theme/common/colors/minimapColors",
    "platform/theme/common/colors/miscColors",
    "platform/theme/common/colors/quickpickColors",
    "platform/theme/common/colors/searchColors",
    "platform/theme/common/colors/chartsColors",
    "workbench/common/theme",
    "workbench/contrib/terminal/common/terminalColorRegistry",
  ])
    await import(/* @vite-ignore */ `${base}/${m}`);
  const util = await import(
    /* @vite-ignore */ `${base}/platform/theme/common/colorUtils`
  );
  return util.getColorRegistry().getColors() as {
    id: string;
    defaults: Record<string, unknown> | null;
  }[];
}

describe("themes", () => {
  it("the JSON files are exactly what the palettes generate (run `npm run build:themes`)", () => {
    for (const p of PALETTES) expect(onDisk(p)).toEqual(themeFor(p));
  });

  it("every theme defines the same keys, and every key is a colour VS Code knows", async () => {
    const known = new Set((await registry()).map((c) => c.id));
    expect(known.size).toBeGreaterThan(300);
    const first = Object.keys(colorsFor(PALETTES[0])).sort();
    for (const p of PALETTES) {
      const keys = Object.keys(colorsFor(p)).sort();
      const extra = p.contrastBorder
        ? ["contrastActiveBorder", "contrastBorder"]
        : [];
      expect(keys.filter((k) => !extra.includes(k))).toEqual(first);
      const unknown = keys.filter((k) => !known.has(k) && !EXTERNAL.test(k));
      expect(unknown, `${p.name} defines keys VS Code does not know`).toEqual(
        [],
      );
    }
  });

  it.each(PALETTES.map((p) => [p.name, p] as const))(
    "%s: every colour pair meets WCAG 2.2 AA",
    (_name, p) => {
      const colors = colorsFor(p);
      const failures: string[] = [];
      for (const pair of PAIRS) {
        const fg = colors[pair.fg];
        const bg = colors[pair.bg];
        if (!fg || !bg) {
          failures.push(`${pair.fg} on ${pair.bg}: a key is missing`);
          continue;
        }
        const got = ratio(fg, bg);
        if (got < pair.min)
          failures.push(
            `${pair.fg} ${fg} on ${pair.bg} ${bg}: ${got.toFixed(2)} < ${pair.min}`,
          );
      }
      expect(failures).toEqual([]);
    },
  );

  it.each(PALETTES.map((p) => [p.name, p] as const))(
    "%s: syntax colours read on the editor background",
    (_name, p) => {
      const bg = colorsFor(p)["editor.background"];
      const tokens = tokenColorsFor(p);
      const failures: string[] = [];
      for (const scope of TOKEN_SCOPES) {
        const rule = tokens.find((t) => t.scope.includes(scope));
        if (!rule) failures.push(`${scope}: no rule`);
        else if (ratio(rule.settings.foreground, bg) < 4.5)
          failures.push(
            `${scope} ${rule.settings.foreground}: ${ratio(rule.settings.foreground, bg).toFixed(2)}`,
          );
      }
      expect(failures).toEqual([]);
    },
  );

  it("the high contrast theme has visible borders and a contrast border key", () => {
    const hc = colorsFor(PALETTES[2]);
    expect(hc.contrastBorder).toBe("#FFFFFF");
    expect(hc["panel.border"]).toBe("#FFFFFF");
    expect(
      ratio(hc["panel.border"], hc["editor.background"]),
    ).toBeGreaterThanOrEqual(7);
  });

  it("the contrast helper matches known values", () => {
    expect(ratio("#FFFFFF", "#000000")).toBeCloseTo(21, 0);
    expect(ratio("#777777", "#FFFFFF")).toBeCloseTo(4.48, 1);
    expect(ratio("#FFFFFF80", "#000000")).toBeLessThan(
      ratio("#FFFFFF", "#000000"),
    );
  });
});
