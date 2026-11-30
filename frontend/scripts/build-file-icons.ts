/** Writes the file icon SVGs and theme JSON from the table in `fileIcons.ts`: `npm run build:icons:files`. */
import { mkdirSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import {
  FOLDER,
  FOLDER_OPEN,
  GENERIC_FILE,
  KINDS,
  fileIconTheme,
  fileSvg,
} from "../src/vscode/theme/fileIcons.ts";

const dir = fileURLToPath(
  new URL("../src/vscode/theme/icons/files/", import.meta.url),
);
mkdirSync(dir, { recursive: true });
writeFileSync(`${dir}file.svg`, GENERIC_FILE);
writeFileSync(`${dir}folder.svg`, FOLDER);
writeFileSync(`${dir}folder-open.svg`, FOLDER_OPEN);
for (const kind of KINDS) writeFileSync(`${dir}${kind.id}.svg`, fileSvg(kind));
writeFileSync(
  fileURLToPath(
    new URL("../src/vscode/theme/file-icon-theme.json", import.meta.url),
  ),
  JSON.stringify(fileIconTheme(), null, 2) + "\n",
);
console.log(`wrote ${KINDS.length + 3} icons and the theme`);
