/**
 * The colours of CodeSPY's workbench themes, as roles (DESIGN.md, plan section 14.1). Each theme is a palette; `colorsFor` and
 * `tokenColorsFor` turn one into VS Code's theme JSON, so every theme defines the same keys from the same roles.
 */
export interface Palette {
  name: string;
  type: "dark" | "light" | "hc-black";
  canvas: string; // editor, panel, terminal
  panel: string; // side bar, activity bar, title bar, status bar
  raised: string; // widgets, menus, quick input, notifications
  divider: string; // borders
  hover: string; // hover and inactive selection
  selection: string; // active selection
  text: string;
  muted: string;
  action: string; // buttons, focus, links, badges
  actionHover: string;
  actionInk: string; // text on an action colour
  evidence: string;
  success: string;
  warning: string;
  danger: string;
  /** Borders that must stay visible (high contrast only). */
  contrastBorder?: string;
  ansi: {
    black: string;
    red: string;
    green: string;
    yellow: string;
    blue: string;
    magenta: string;
    cyan: string;
    white: string;
  };
  tokens: {
    comment: string;
    keyword: string;
    string: string;
    number: string;
    function: string;
    type: string;
  };
  /** Added and removed text in diffs, with alpha so the text stays readable over them. */
  insertedBg: string;
  removedBg: string;
}

export const DARK: Palette = {
  name: "CodeSPY Dark",
  type: "dark",
  canvas: "#11151B",
  panel: "#171D26",
  raised: "#202938",
  divider: "#344154",
  hover: "#222B38",
  selection: "#2D3E5C",
  text: "#E7EDF5",
  muted: "#A2AFC1",
  action: "#91B4FF",
  actionHover: "#B0C9FF",
  actionInk: "#0B1220",
  evidence: "#6BC7BC",
  success: "#7FD39B",
  warning: "#E6C27A",
  danger: "#F48771",
  ansi: {
    black: "#3A4658",
    red: "#F48771",
    green: "#7FD39B",
    yellow: "#E6C27A",
    blue: "#91B4FF",
    magenta: "#C6B4FF",
    cyan: "#6BC7BC",
    white: "#E7EDF5",
  },
  tokens: {
    comment: "#8FA3B8",
    keyword: "#91B4FF",
    string: "#6BC7BC",
    number: "#E6C27A",
    function: "#C6B4FF",
    type: "#9AD1F5",
  },
  insertedBg: "#2EA04340",
  removedBg: "#F8514940",
};

export const LIGHT: Palette = {
  name: "CodeSPY Light",
  type: "light",
  canvas: "#FFFFFF",
  panel: "#F1F4F8",
  raised: "#FFFFFF",
  divider: "#C5CEDA",
  hover: "#E6EBF2",
  selection: "#CFE0FF",
  text: "#1B2430",
  muted: "#4A586B",
  action: "#1F5FD1",
  actionHover: "#174BA8",
  actionInk: "#FFFFFF",
  evidence: "#0B7A6E",
  success: "#1B6E3C",
  warning: "#8A5A00",
  danger: "#B3261E",
  ansi: {
    black: "#1B2430",
    red: "#B3261E",
    green: "#1B6E3C",
    yellow: "#7A5200",
    blue: "#1F5FD1",
    magenta: "#7A3CC2",
    cyan: "#0B6E83",
    white: "#4A586B",
  },
  tokens: {
    comment: "#566478",
    keyword: "#1F5FD1",
    string: "#0B6E5F",
    number: "#8A5A00",
    function: "#6B34B8",
    type: "#0B5C8A",
  },
  insertedBg: "#2EA04333",
  removedBg: "#F8514933",
};

export const HIGH_CONTRAST: Palette = {
  name: "CodeSPY High Contrast",
  type: "hc-black",
  canvas: "#000000",
  panel: "#000000",
  raised: "#0B0B0B",
  divider: "#FFFFFF",
  hover: "#1A1A1A",
  selection: "#0F3A8A",
  text: "#FFFFFF",
  muted: "#E6E6E6",
  action: "#7DB2FF",
  actionHover: "#A8CCFF",
  actionInk: "#000000",
  evidence: "#5FE3D0",
  success: "#6FE59A",
  warning: "#FFD866",
  danger: "#FF8A80",
  contrastBorder: "#FFFFFF",
  ansi: {
    black: "#000000",
    red: "#FF8A80",
    green: "#6FE59A",
    yellow: "#FFD866",
    blue: "#7DB2FF",
    magenta: "#D7B8FF",
    cyan: "#5FE3D0",
    white: "#FFFFFF",
  },
  tokens: {
    comment: "#C9D4E2",
    keyword: "#7DB2FF",
    string: "#5FE3D0",
    number: "#FFD866",
    function: "#D7B8FF",
    type: "#A8D8FF",
  },
  insertedBg: "#2EA04355",
  removedBg: "#F8514955",
};

export const PALETTES = [DARK, LIGHT, HIGH_CONTRAST] as const;

export function colorsFor(p: Palette): Record<string, string> {
  const border = p.contrastBorder ?? p.divider;
  const c: Record<string, string> = {
    // base
    foreground: p.text,
    descriptionForeground: p.muted,
    disabledForeground: p.muted,
    errorForeground: p.danger,
    focusBorder: p.action,
    "widget.shadow": "#00000066",
    "widget.border": border,
    "icon.foreground": p.text,
    "selection.background": p.selection,
    "textLink.foreground": p.action,
    "textLink.activeForeground": p.actionHover,
    "textBlockQuote.background": p.panel,
    "textCodeBlock.background": p.panel,
    "textPreformat.foreground": p.text,
    "toolbar.hoverBackground": p.hover,
    "scrollbar.shadow": "#00000033",
    "scrollbarSlider.background": `${p.muted}33`,
    "scrollbarSlider.hoverBackground": `${p.muted}55`,
    "scrollbarSlider.activeBackground": `${p.muted}77`,
    "progressBar.background": p.action,
    // editor
    "editor.background": p.canvas,
    "editor.foreground": p.text,
    "editor.selectionBackground": p.selection,
    "editor.inactiveSelectionBackground": p.hover,
    "editor.selectionHighlightBackground": `${p.action}33`,
    "editor.wordHighlightBackground": `${p.action}33`,
    "editor.findMatchBackground": `${p.warning}66`,
    "editor.findMatchHighlightBackground": `${p.warning}33`,
    "editor.lineHighlightBackground": p.hover,
    "editor.lineHighlightBorder": "#00000000",
    "editorCursor.foreground": p.text,
    "editorLineNumber.foreground": p.muted,
    "editorLineNumber.activeForeground": p.text,
    "editorIndentGuide.background1": `${p.muted}33`,
    "editorIndentGuide.activeBackground1": `${p.muted}77`,
    "editorWhitespace.foreground": `${p.muted}55`,
    "editorRuler.foreground": `${p.muted}33`,
    "editorBracketMatch.background": `${p.action}33`,
    "editorBracketMatch.border": p.action,
    "editorLink.activeForeground": p.action,
    "editorGutter.background": p.canvas,
    "editorGutter.modifiedBackground": p.action,
    "editorGutter.addedBackground": p.success,
    "editorGutter.deletedBackground": p.danger,
    "editorError.foreground": p.danger,
    "editorWarning.foreground": p.warning,
    "editorInfo.foreground": p.action,
    "editorHint.foreground": p.muted,
    "editorWidget.background": p.raised,
    "editorWidget.foreground": p.text,
    "editorWidget.border": border,
    "editorSuggestWidget.background": p.raised,
    "editorSuggestWidget.foreground": p.text,
    "editorSuggestWidget.border": border,
    "editorSuggestWidget.selectedBackground": p.selection,
    "editorHoverWidget.background": p.raised,
    "editorHoverWidget.foreground": p.text,
    "editorHoverWidget.border": border,
    "editorGroup.border": border,
    "editorGroupHeader.tabsBackground": p.panel,
    "editorGroupHeader.tabsBorder": border,
    "editorOverviewRuler.border": "#00000000",
    "peekView.border": p.action,
    "peekViewEditor.background": p.canvas,
    "peekViewResult.background": p.panel,
    "peekViewResult.lineForeground": p.text,
    "peekViewResult.selectionBackground": p.selection,
    "peekViewResult.selectionForeground": p.text,
    "peekViewTitle.background": p.raised,
    "peekViewTitleLabel.foreground": p.text,
    "peekViewTitleDescription.foreground": p.muted,
    // diff
    "diffEditor.insertedTextBackground": p.insertedBg,
    "diffEditor.removedTextBackground": p.removedBg,
    "diffEditor.insertedLineBackground": `${p.insertedBg.slice(0, 7)}22`,
    "diffEditor.removedLineBackground": `${p.removedBg.slice(0, 7)}22`,
    // workbench parts
    "sideBar.background": p.panel,
    "sideBar.foreground": p.text,
    "sideBar.border": border,
    "sideBarTitle.foreground": p.text,
    "sideBarSectionHeader.background": p.panel,
    "sideBarSectionHeader.foreground": p.text,
    "sideBarSectionHeader.border": border,
    "activityBar.background": p.panel,
    "activityBar.foreground": p.text,
    "activityBar.inactiveForeground": p.muted,
    "activityBar.border": border,
    "activityBar.activeBorder": p.action,
    "activityBarBadge.background": p.action,
    "activityBarBadge.foreground": p.actionInk,
    "titleBar.activeBackground": p.panel,
    "titleBar.activeForeground": p.text,
    "titleBar.inactiveBackground": p.panel,
    "titleBar.inactiveForeground": p.muted,
    "titleBar.border": border,
    "statusBar.background": p.panel,
    "statusBar.foreground": p.text,
    "statusBar.border": border,
    "statusBar.noFolderBackground": p.panel,
    "statusBar.debuggingBackground": p.panel,
    "statusBarItem.hoverBackground": p.hover,
    "statusBarItem.activeBackground": p.selection,
    "statusBarItem.errorBackground": p.danger,
    "statusBarItem.errorForeground": p.actionInk,
    "statusBarItem.warningBackground": p.warning,
    "statusBarItem.warningForeground": p.actionInk,
    "tab.activeBackground": p.canvas,
    "tab.activeForeground": p.text,
    "tab.activeBorderTop": p.action,
    "tab.inactiveBackground": p.panel,
    "tab.inactiveForeground": p.muted,
    "tab.hoverBackground": p.hover,
    "tab.border": border,
    "tab.unfocusedActiveForeground": p.muted,
    "panel.background": p.canvas,
    "panel.border": border,
    "panelTitle.activeForeground": p.text,
    "panelTitle.activeBorder": p.action,
    "panelTitle.inactiveForeground": p.muted,
    "panelSectionHeader.background": p.panel,
    "terminal.background": p.canvas,
    "terminal.foreground": p.text,
    "terminal.selectionBackground": p.selection,
    "terminalCursor.foreground": p.text,
    "terminal.ansiBlack": p.ansi.black,
    "terminal.ansiRed": p.ansi.red,
    "terminal.ansiGreen": p.ansi.green,
    "terminal.ansiYellow": p.ansi.yellow,
    "terminal.ansiBlue": p.ansi.blue,
    "terminal.ansiMagenta": p.ansi.magenta,
    "terminal.ansiCyan": p.ansi.cyan,
    "terminal.ansiWhite": p.ansi.white,
    "terminal.ansiBrightBlack": p.muted,
    "terminal.ansiBrightRed": p.ansi.red,
    "terminal.ansiBrightGreen": p.ansi.green,
    "terminal.ansiBrightYellow": p.ansi.yellow,
    "terminal.ansiBrightBlue": p.ansi.blue,
    "terminal.ansiBrightMagenta": p.ansi.magenta,
    "terminal.ansiBrightCyan": p.ansi.cyan,
    "terminal.ansiBrightWhite": p.text,
    // lists and trees
    "list.activeSelectionBackground": p.selection,
    "list.activeSelectionForeground": p.text,
    "list.inactiveSelectionBackground": p.hover,
    "list.inactiveSelectionForeground": p.text,
    "list.hoverBackground": p.hover,
    "list.hoverForeground": p.text,
    "list.focusBackground": p.selection,
    "list.focusForeground": p.text,
    "list.highlightForeground": p.action,
    "list.errorForeground": p.danger,
    "list.warningForeground": p.warning,
    "tree.indentGuidesStroke": `${p.muted}55`,
    // widgets
    "quickInput.background": p.raised,
    "quickInput.foreground": p.text,
    "quickInputTitle.background": p.raised,
    "quickInputList.focusBackground": p.selection,
    "quickInputList.focusForeground": p.text,
    "pickerGroup.foreground": p.action,
    "pickerGroup.border": border,
    "menu.background": p.raised,
    "menu.foreground": p.text,
    "menu.selectionBackground": p.selection,
    "menu.selectionForeground": p.text,
    "menu.separatorBackground": border,
    "menu.border": border,
    "notifications.background": p.raised,
    "notifications.foreground": p.text,
    "notifications.border": border,
    "notificationCenterHeader.background": p.panel,
    "notificationToast.border": border,
    "dropdown.background": p.raised,
    "dropdown.foreground": p.text,
    "dropdown.border": border,
    "input.background": p.canvas,
    "input.foreground": p.text,
    "input.border": border,
    "input.placeholderForeground": p.muted,
    "inputOption.activeBackground": `${p.action}44`,
    "inputOption.activeBorder": p.action,
    "inputValidation.errorBackground": p.raised,
    "inputValidation.errorBorder": p.danger,
    "inputValidation.errorForeground": p.text,
    "inputValidation.warningBackground": p.raised,
    "inputValidation.warningBorder": p.warning,
    "inputValidation.warningForeground": p.text,
    "inputValidation.infoBackground": p.raised,
    "inputValidation.infoBorder": p.action,
    "inputValidation.infoForeground": p.text,
    "button.background": p.action,
    "button.foreground": p.actionInk,
    "button.hoverBackground": p.actionHover,
    "button.secondaryBackground": p.hover,
    "button.secondaryForeground": p.text,
    "button.secondaryHoverBackground": p.selection,
    "checkbox.background": p.canvas,
    "checkbox.foreground": p.text,
    "checkbox.border": border,
    "badge.background": p.action,
    "badge.foreground": p.actionInk,
    // source control, git, test, charts
    "gitDecoration.addedResourceForeground": p.success,
    "gitDecoration.modifiedResourceForeground": p.action,
    "gitDecoration.deletedResourceForeground": p.danger,
    "gitDecoration.untrackedResourceForeground": p.success,
    "gitDecoration.ignoredResourceForeground": p.muted,
    "gitDecoration.conflictingResourceForeground": p.warning,
    "scm.providerBorder": border,
    "testing.iconPassed": p.success,
    "testing.iconFailed": p.danger,
    "testing.iconErrored": p.danger,
    "testing.iconQueued": p.warning,
    "problemsErrorIcon.foreground": p.danger,
    "problemsWarningIcon.foreground": p.warning,
    "problemsInfoIcon.foreground": p.action,
    "symbolIcon.functionForeground": p.tokens.function,
    "symbolIcon.classForeground": p.tokens.type,
    "breadcrumb.foreground": p.muted,
    "breadcrumb.focusForeground": p.text,
    "breadcrumb.activeSelectionForeground": p.text,
    "breadcrumbPicker.background": p.raised,
    "charts.foreground": p.text,
    "charts.blue": p.action,
    "charts.green": p.success,
    "charts.red": p.danger,
    "charts.yellow": p.warning,
    "charts.purple": p.tokens.function,
    "charts.orange": p.warning,
    // CodeSPY's own colour, for evidence claims
    "codespy.evidence": p.evidence,
  };
  if (p.contrastBorder) {
    c.contrastBorder = p.contrastBorder;
    c.contrastActiveBorder = p.action;
  }
  return c;
}

export function tokenColorsFor(
  p: Palette,
): { scope: string[]; settings: { foreground: string; fontStyle?: string } }[] {
  return [
    {
      scope: ["comment"],
      settings: { foreground: p.tokens.comment, fontStyle: "italic" },
    },
    {
      scope: ["keyword", "storage"],
      settings: { foreground: p.tokens.keyword },
    },
    { scope: ["string"], settings: { foreground: p.tokens.string } },
    { scope: ["constant.numeric"], settings: { foreground: p.tokens.number } },
    {
      scope: ["entity.name.function", "support.function"],
      settings: { foreground: p.tokens.function },
    },
    {
      scope: ["entity.name.type", "entity.name.class"],
      settings: { foreground: p.tokens.type },
    },
  ];
}

export function themeFor(p: Palette) {
  return {
    name: p.name,
    type: p.type,
    colors: colorsFor(p),
    tokenColors: tokenColorsFor(p),
  };
}
