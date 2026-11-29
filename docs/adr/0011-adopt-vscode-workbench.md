# ADR 0011: Adopt VS Code's own workbench (draft)

Status: draft, awaiting the owner. Evidence: [the VSC-0 spike](../engineering/vscode-workbench-spike.md). Revisits
[ADR 0010](0010-workbench-and-editor-architecture.md) decision 1.

## Context

The owner wants the IDE to be VS Code itself, changing only colours and icons. The spike ran `monaco-vscode-api`
(MIT, Code - OSS 1.145.2) in the browser with CodeSPY's file systems, theme, icons, a custom view, a custom editor and a
terminal backend, without patching the library.

## Options

1. **Adopt the workbench now, as measured.** Meets 4 of 5 go criteria; fails the axe criterion (1 serious finding that
   only a library patch removes) and sits at 3.97 MB brotli against a 4 MB limit.
2. **Adopt with two criteria amended.** Accept a documented exception for `nested-interactive` on VS Code's own pane
   header (fix `target-size` and `link-in-text-block` in the theme), count the download budget in brotli with the
   chat stack lazy-loaded or left out, and accept `'wasm-unsafe-eval'` in `script-src`. Recommended.
3. **Keep the React shell** (ADR 0010 as it stands). Zero accessibility regressions and a small bundle, at the cost of
   rebuilding editor features VS Code already has.

## Proposed decision (if option 2)

- The workbench is adopted behind its own entry (`vscode.html`), pinned exactly, with the React shell kept until parity.
- The agent stays the React `AgentPanel` as a custom view (V6b). The Chat participant route (V6a) is deferred.
- Persistence follows the storage allowlist; nothing about sources or queries is stored in the browser.
- The CSP gains `'wasm-unsafe-eval'` only, recorded in the acceptance document.
- Upstream reports: the `initialized` page error and the missing `IMcpService` override.

## Consequences

- About 4 MB of compressed JavaScript before the agent; every library upgrade needs the measurements re-run.
- Accessibility depends on upstream markup we cannot patch; the exception must be reviewed at each upgrade.
- A fixed local entitlement object and API proposals are needed for any later Chat route.
