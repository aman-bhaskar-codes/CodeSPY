import type { DiffFile, Hunk } from "../protocol";

/** Splits a hunk's unified-diff preview into the text before and after the change. */
export function splitPreview(preview: string): {
  original: string;
  modified: string;
} {
  const original: string[] = [];
  const modified: string[] = [];
  for (const line of preview.split("\n")) {
    if (line.startsWith("-")) original.push(line.slice(1));
    else if (line.startsWith("+")) modified.push(line.slice(1));
    else {
      const text = line.startsWith(" ") ? line.slice(1) : line;
      original.push(text);
      modified.push(text);
    }
  }
  return { original: original.join("\n"), modified: modified.join("\n") };
}

export function hunkHeader(hunk: Hunk): string {
  return `@@ -${hunk.old_start},${hunk.old_lines} +${hunk.new_start},${hunk.new_lines} @@`;
}

/** Added and removed line counts of a patch, from the previews. */
export function countChanges(files: readonly DiffFile[]): {
  hunks: number;
  added: number;
  removed: number;
} {
  let hunks = 0;
  let added = 0;
  let removed = 0;
  for (const file of files)
    for (const hunk of file.hunks ?? []) {
      hunks += 1;
      for (const line of (hunk.preview ?? "").split("\n")) {
        if (line.startsWith("+")) added += 1;
        else if (line.startsWith("-")) removed += 1;
      }
    }
  return { hunks, added, removed };
}
