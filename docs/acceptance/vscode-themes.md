# VSC-11: colour themes

Status: **partial**. Three themes (Dark, Light, High Contrast) are generated from one palette module, every colour pair meets WCAG 2.2 AA in each, and every key they define is a colour VS Code knows.
Full coverage of VS Code's colour keys and the owner's screenshot approval are not done.

## Built (`frontend/src/vscode/theme/`)
- `palette.ts`: a role palette per theme (canvas, panel, raised surface, divider, hover, selection, text, muted, action and its hover and ink, evidence, success, warning, danger, terminal ANSI colours, syntax colours, diff
  tints) and `colorsFor` / `tokenColorsFor` / `themeFor`, which turn a palette into VS Code's theme JSON: about 250 colour keys per theme (the old dark theme defined 56), covering base, editor, diff, peek view, workbench
  parts, tabs, lists, widgets, inputs, buttons, badges, terminal, source control, git, test and chart colours, plus `codespy.evidence`.
- `codespy-dark.json`, `codespy-light.json`, `codespy-hc.json`: written by `npm run build:themes` (`node scripts/build-themes.ts`, no extra dependency); a test fails if a JSON file differs from what the palette generates.
  The dark palette keeps the DESIGN.md roles; the High Contrast theme uses white borders and the `contrastBorder` keys.
- `contrast.ts`: WCAG 2.2 contrast (translucent colours blended over their background) and the list of pairs read against each other: editor, side bar, activity bar, title bar, status bar, tabs, panel titles, buttons, inputs, lists, menus,
  quick input, notifications, widgets, badges, links, errors, breadcrumbs, the terminal's foreground and fourteen ANSI colours, focus border, git colours and the evidence colour. Syntax colours are checked against the editor background.
- The extension manifest lists all three themes; the default stays CodeSPY Dark.

## Verified
- `themes.test.ts` (10 tests): JSON in sync, same keys in every theme, every key known (against the colour registry loaded from the workbench packages, 549 ids, plus a short list of documented ids from modules the test cannot load), AA for every pair in all
  three themes, syntax colours at 4.5:1, high-contrast borders at 7:1 or better, and the contrast helper against known values. Whole suite, typecheck and lint pass.
- Live (fixture workbench): the colour theme picker lists CodeSPY Dark, Light and High Contrast under the right groups; choosing CodeSPY Light turned the whole workbench light (white editor, light panels, dark text and a light terminal).

## Not done
- **Full key coverage.** VS Code has about 550 colour ids; about 260 in the groups the workbench uses are not defined by these themes, and some of them have a fixed default colour of VS Code's own palette (hover and
  unfocused tab states, snippets, bracket colours, inlay hints, find highlights and others). A theme that defines every key, or a check that none falls back to a fixed default, is still to do.
- The High Contrast theme was not looked at live (the picker did not open on my second try); its contrast and borders are covered by the tests only. Screenshots for the owner's approval were not made.
- The pair list is a choice of what is read against what; a real review of each screen in each theme (including the React surfaces through `bridge.css`, which assume dark fallbacks) has not been done.
- A `--vscode-*` token check for the product and file icon themes belongs to VSC-12.

## A note on tooling
My first attempt ran `npx vite-node`, which fetched `vite-node@6.0.0` into npx's cache for that one run (it is not in `package.json` or the lockfile). The script was then switched to Node's own TypeScript support so nothing extra is needed.
