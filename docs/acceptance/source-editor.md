# Acceptance: the source editor

Scope: the read-only editor that shows a file through the redacted source-view contract. Architecture is in
[ADR 0010](../adr/0010-workbench-and-editor-architecture.md).

## What exists

| Part                                                                | Where                                                         |
| ------------------------------------------------------------------- | ------------------------------------------------------------- |
| Monaco 0.57.0 as a pinned dependency, workers bundled by Vite       | `frontend/package.json`, `src/features/editor/monacoSetup.ts` |
| Read-only editor, loaded on first use                               | `src/features/editor/MonacoView.tsx`, `CodeEditor.tsx`        |
| Plain numbered lines where Monaco cannot run or fails to load       | `src/features/source/SourceTable.tsx`                         |
| Theme from the design tokens; comment colour set for 4.5:1 contrast | `monacoSetup.ts`                                              |
| Path to language mapping                                            | `src/features/editor/languages.ts`                            |
| Byte-range parameters in the source-view client call                | `src/api/client.ts` (`start_byte`, `end_byte`)                |
| Browser test page and tests                                         | `frontend/tests/harness/source.*`, `tests/e2e/editor.spec.ts` |

## Checks

1. **Nothing comes from another origin.** With the editor open, every request and every worker script is from the page's own
   origin (`editor.spec.ts`, first test).
2. **No accessibility violations** under WCAG 2.0/2.1/2.2 A and AA (axe), with the editor mounted. The stock comment colour
   failed contrast at 4.2:1, so the theme sets one at about 6:1.
3. **A 50,000-line file renders in under a second** once the editor is loaded, with only the visible lines in the page.
4. **Read-only and keyboard-reachable:** the input has an accessible name, typing and Enter change nothing, Ctrl+End reaches
   the last line.
5. **The first bundle barely moves:** main script 519.08 to 521.76 kB (151.88 kB gzip, +0.75%); the editor is a separate
   1.3 MB lazy chunk with its workers.
6. The existing source-view unit tests pass unchanged (the plain-lines path is what they exercise), and all 31 fixture
   browser tests pass.

## Decisions and limits

- Language services (TypeScript, JSON, CSS diagnostics) are switched off: the text is redacted and often partial, so they
  would only draw misleading error marks. Colouring comes from the Monarch grammars.
- The content security policy is not part of this step: nothing in the repository sets one yet. When it is delivered,
  `worker-src 'self'` holds because workers are bundled, and `style-src` needs `'unsafe-inline'` because Monaco injects
  styles at runtime; both are to be confirmed against the delivered policy.
- The retrieval view still sends line numbers the server ignores (the server reads byte ranges); that caller is unchanged.
- Editing, the diff editor and evidence markers in the gutter come with later work.
