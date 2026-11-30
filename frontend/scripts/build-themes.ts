/** Writes the three theme JSON files from the palettes: `npm run build:themes`. */
import { writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { PALETTES, themeFor } from "../src/vscode/theme/palette.ts";

const FILES: Record<string, string> = {
  "CodeSPY Dark": "codespy-dark.json",
  "CodeSPY Light": "codespy-light.json",
  "CodeSPY High Contrast": "codespy-hc.json",
};

for (const palette of PALETTES) {
  const path = fileURLToPath(
    new URL(`../src/vscode/theme/${FILES[palette.name]}`, import.meta.url),
  );
  writeFileSync(path, JSON.stringify(themeFor(palette), null, 2) + "\n");
  console.log("wrote", path);
}
