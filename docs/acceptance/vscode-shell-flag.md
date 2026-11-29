# Workbench shell behind a flag (VSC-1)

The VS Code workbench boots from its own entry (`/vscode.html`) mounted inside `SessionBoundary`; the classic React
shell is unchanged and stays the default.

- Choice: `?shell=vscode` or `?shell=classic`, remembered in `localStorage` key `codespy.shell` (harmless preference).
  The classic entry sends a `vscode` choice to `/vscode.html`; the workbench entry sends `?shell=classic` back to `/`.
- The Chat stack (about 1.4 MB brotli) is not in the base build; `?chat=1` loads it by dynamic import (ADR 0011).
- Files: `src/vscode/{bootstrap,workbenchConfig,services,product,chatStack,WorkbenchHost}`, `src/vscode/main.tsx`,
  `src/workspace/shellPreference.ts`.

## Verified (2026-11-29)

| Check | Result |
|---|---|
| `tsc --noEmit`, `npm run build` | pass |
| `vitest run` | 61 files, 347 tests pass |
| `test:e2e:fixture` (classic shell) | 56 pass |
| `playwright -c playwright.vscode.config.ts` (boot, branding, off-origin, upload/download, view, editor, terminal, chat) | 8 pass |

Gap: the production hosting of the second build (`dist-vscode`) is not wired into `npm run build`; the known
`initialized` page error from the configuration service remains (see the spike report).
