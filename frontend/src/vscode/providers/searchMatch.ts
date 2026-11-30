/** Pure helpers for the workspace search provider: match ranges inside a result line, glob lists, file-name matching. */

export interface PatternInfo {
  pattern: string;
  isRegExp?: boolean;
  isCaseSensitive?: boolean;
  isWordMatch?: boolean;
}

const escapeRegExp = (text: string) =>
  text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** The pattern as a JavaScript regular expression, or ``null`` when the person's own expression does not parse here. */
export function lineRegExp(info: PatternInfo): RegExp | null {
  const source = info.isRegExp ? info.pattern : escapeRegExp(info.pattern);
  const wrapped = info.isWordMatch ? `\\b(?:${source})\\b` : source;
  try {
    return new RegExp(wrapped, info.isCaseSensitive ? "g" : "gi");
  } catch {
    return null;
  }
}

export interface ColumnRange {
  /** One-based, end exclusive: the shape VS Code's search ranges use. */
  startColumn: number;
  endColumn: number;
}

/** Every match of the pattern in one line (empty matches are skipped, so a pattern like `a*` cannot loop). */
export function matchRanges(text: string, info: PatternInfo): ColumnRange[] {
  const re = lineRegExp(info);
  if (!re)
    return [
      { startColumn: 1, endColumn: Math.max(2, Math.min(text.length + 1, 2)) },
    ];
  const ranges: ColumnRange[] = [];
  for (const m of text.matchAll(re)) {
    if (m[0].length === 0) continue;
    ranges.push({
      startColumn: m.index + 1,
      endColumn: m.index + 1 + m[0].length,
    });
    if (ranges.length >= 100) break;
  }
  return ranges.length ? ranges : [{ startColumn: 1, endColumn: 2 }];
}

/** The truthy keys of a glob expression object (`{ "**\/*.py": true }`) as a list of patterns. */
export function globList(
  expression: Record<string, unknown> | undefined,
): string[] {
  if (!expression) return [];
  return Object.entries(expression)
    .filter(([, value]) => value === true)
    .map(([glob]) => glob)
    .slice(0, 20);
}

/** True when the characters of the pattern appear in order in the path (case-insensitive), the loose match Quick Open then ranks. */
export function fuzzyPath(path: string, pattern: string): boolean {
  const wanted = pattern.replace(/\s+/g, "").toLowerCase();
  if (!wanted) return true;
  const haystack = path.toLowerCase();
  let at = 0;
  for (const ch of wanted) {
    at = haystack.indexOf(ch, at);
    if (at === -1) return false;
    at++;
  }
  return true;
}
