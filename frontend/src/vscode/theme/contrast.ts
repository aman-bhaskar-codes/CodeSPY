/** WCAG 2.2 contrast, for checking the theme's colour pairs. Colours are `#RRGGBB` or `#RRGGBBAA` (alpha is blended over a background). */

export function parse(hex: string): [number, number, number, number] {
  const m = /^#([0-9a-fA-F]{6})([0-9a-fA-F]{2})?$/.exec(hex);
  if (!m) throw new Error(`not a colour: ${hex}`);
  const n = parseInt(m[1], 16);
  return [
    (n >> 16) & 255,
    (n >> 8) & 255,
    n & 255,
    m[2] ? parseInt(m[2], 16) / 255 : 1,
  ];
}

export function blend(fg: string, over: string): [number, number, number] {
  const [r, g, b, a] = parse(fg);
  const [or, og, ob] = parse(over);
  return [r * a + or * (1 - a), g * a + og * (1 - a), b * a + ob * (1 - a)];
}

function luminance([r, g, b]: [number, number, number]): number {
  const channel = (v: number) => {
    const s = v / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
}

/** The contrast ratio of ``fg`` on ``bg`` (a translucent foreground is blended over the background first). */
export function ratio(fg: string, bg: string): number {
  const back = blend(bg, "#000000");
  const front = blend(
    fg,
    `#${back.map((v) => Math.round(v).toString(16).padStart(2, "0")).join("")}`,
  );
  const [a, b] = [luminance(front), luminance(back)];
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

export interface Pair {
  fg: string;
  bg: string;
  /** 4.5 for text, 3 for icons and other graphics. */
  min: number;
}

const text = (fg: string, bg: string): Pair => ({ fg, bg, min: 4.5 });
const graphic = (fg: string, bg: string): Pair => ({ fg, bg, min: 3 });

/** The theme keys that are read against each other. */
export const PAIRS: Pair[] = [
  text("editor.foreground", "editor.background"),
  text("foreground", "editor.background"),
  text("foreground", "sideBar.background"),
  text("sideBar.foreground", "sideBar.background"),
  text("descriptionForeground", "sideBar.background"),
  text("descriptionForeground", "editor.background"),
  text("editorLineNumber.foreground", "editor.background"),
  text("editorLineNumber.activeForeground", "editor.background"),
  text("activityBar.foreground", "activityBar.background"),
  graphic("activityBar.inactiveForeground", "activityBar.background"),
  text("titleBar.activeForeground", "titleBar.activeBackground"),
  text("titleBar.inactiveForeground", "titleBar.inactiveBackground"),
  text("statusBar.foreground", "statusBar.background"),
  text("tab.activeForeground", "tab.activeBackground"),
  text("tab.inactiveForeground", "tab.inactiveBackground"),
  text("panelTitle.activeForeground", "panel.background"),
  text("panelTitle.inactiveForeground", "panel.background"),
  text("button.foreground", "button.background"),
  text("button.foreground", "button.hoverBackground"),
  text("button.secondaryForeground", "button.secondaryBackground"),
  text("input.foreground", "input.background"),
  text("input.placeholderForeground", "input.background"),
  text("list.activeSelectionForeground", "list.activeSelectionBackground"),
  text("list.inactiveSelectionForeground", "list.inactiveSelectionBackground"),
  text("list.hoverForeground", "list.hoverBackground"),
  text("menu.foreground", "menu.background"),
  text("menu.selectionForeground", "menu.selectionBackground"),
  text("quickInput.foreground", "quickInput.background"),
  text("quickInputList.focusForeground", "quickInputList.focusBackground"),
  text("notifications.foreground", "notifications.background"),
  text("editorWidget.foreground", "editorWidget.background"),
  text("editorHoverWidget.foreground", "editorHoverWidget.background"),
  text("dropdown.foreground", "dropdown.background"),
  text("badge.foreground", "badge.background"),
  text("activityBarBadge.foreground", "activityBarBadge.background"),
  text("statusBarItem.errorForeground", "statusBarItem.errorBackground"),
  text("statusBarItem.warningForeground", "statusBarItem.warningBackground"),
  text("textLink.foreground", "editor.background"),
  text("textLink.foreground", "sideBar.background"),
  text("errorForeground", "editor.background"),
  text("editorError.foreground", "editor.background"),
  text("editorWarning.foreground", "editor.background"),
  text("breadcrumb.foreground", "editor.background"),
  text("terminal.foreground", "terminal.background"),
  ...["Red", "Green", "Yellow", "Blue", "Magenta", "Cyan", "White"].map((c) =>
    text(`terminal.ansi${c}`, "terminal.background"),
  ),
  ...["Red", "Green", "Yellow", "Blue", "Magenta", "Cyan", "White"].map((c) =>
    text(`terminal.ansiBright${c}`, "terminal.background"),
  ),
  text("terminal.ansiBrightBlack", "terminal.background"),
  graphic("focusBorder", "editor.background"),
  text("gitDecoration.addedResourceForeground", "sideBar.background"),
  text("gitDecoration.modifiedResourceForeground", "sideBar.background"),
  text("gitDecoration.deletedResourceForeground", "sideBar.background"),
  text("codespy.evidence", "editor.background"),
];

/** Syntax colours against the editor background. */
export const TOKEN_SCOPES = [
  "comment",
  "keyword",
  "string",
  "constant.numeric",
  "entity.name.function",
  "entity.name.type",
] as const;
