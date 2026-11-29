# VS Code workbench spike (VSC-0)

Branch `spike/vscode-workbench`, started 2026-11-29. Question: can CodeSPY adopt VS Code's own workbench in the
browser, with only colours and icons changed, without breaking its security and accessibility rules? The existing
React shell was not changed. The spike lives in `frontend/src/vscode`, `frontend/vscode.html`,
`frontend/vite.config.vscode.ts` and `frontend/tests/vscode`.

## What was built

- `@codingame/monaco-vscode-*` 40.1.1 (MIT, Code - OSS 1.145.2), pinned exactly. The workbench boots from an isolated
  `vscode.html` entry with its own Vite config (dev 5200, preview 5201).
- A multi-root workspace: an editable `codespy-workspace:` folder and a read-only `codespy-snapshot:` folder over a
  fixture snapshot, both in-memory file systems registered with `registerCustomProvider`.
- Native **Upload** and **Download** on the file system (explorer menu), working against the provider.
- One custom view (`codespy.agent`, secondary bar) mounting the existing React `AgentPanel` over a recorded session.
- One editor pane (`*.codespy-report`) mounting `StructuralReportView` through `SimpleEditorPane`.
- A terminal backend (`SimpleTerminalBackend`) wired to the existing terminal WebSocket client (faked in the test).
- Draft theme "CodeSPY Dark" (DESIGN.md palette) and a 10-glyph product icon theme (own icon font).
- A storage allowlist: only `codespy.state.*` and the loader's own keys persist; nothing about sources or queries.
- V6a trial: a chat participant, a stub language-model provider, a tool with a confirmation, and a text edit.

## Measurements

Production build, served by `vite preview`, headless Chrome on an Apple-silicon laptop, no throttling.

| Measure | Core workbench | With the V6a chat stack |
|---|---|---|
| Ready (`data-workbench="ready"`) | 0.84 to 0.87 s | 1.2 to 1.4 s |
| Requests to ready | 26 | 24 to 29 |
| Initial download, brotli | **3.97 MB** (gzip 4.43 MB, raw 17.5 MB) | **5.34 MB** (gzip 5.96 MB, raw 23.5 MB) |
| Largest chunks (raw) | 9.5 MB workbench, 5.7 MB shared, 1.8 MB activity | 15.3 MB workbench, 5.8 MB multi-diff widget |
| Off-origin requests | 0 | 0 |

Not measured: Fast 4G throttled timings, and low-end devices.

## CSP (criterion 1)

Baseline is the policy in `docs/acceptance/content-security-policy.md`. Running every scenario (explorer, search,
settings, secondary bar, terminal, Markdown preview, chat) against it produced one violation, and one addition fixes it:

```
script-src 'self' 'wasm-unsafe-eval'
```

(WebAssembly for the TextMate and Oniguruma grammars.) No `unsafe-eval`, no other change; `style-src 'unsafe-inline'`,
`worker-src blob:` and `img-src data:` were already there. Zero off-origin requests. This addition needs the owner's
acceptance, because the plan said "no unsafe-eval".

## Accessibility (criterion 3)

axe (WCAG 2.2 A and AA) on the same three screens, old shell against the workbench:

| Screen | Old shell | Workbench |
|---|---|---|
| Explorer | 0 | 1 serious: `link-in-text-block` |
| File open | 0 | 3 serious: `link-in-text-block`, `nested-interactive`, `target-size` |
| Agent view open | n/a | 2 serious: `nested-interactive`, `target-size` |

- `target-size` (the explorer's small action icons) and `link-in-text-block` can be fixed with CSS overrides in the theme.
- `nested-interactive` is the stock pane header (a draggable, expandable header that contains buttons). It is
  VS Code's own markup and cannot be fixed without patching the library, which the spike must not do.
- Colour contrast problems found earlier were in our own draft theme and were fixed there.

## Storage (privacy)

Scrubbing localStorage and IndexedDB after a session that opened files, searched and used chat found no source text
and no query text. Keys present: `codespy.state.application`, `codespy.state.workspace`, `monaco-parts-splash`,
`DefaultOverridesCacheExists`.

## V6a and V6b

Works with no library patch: the default chat participant (`isDefault`, mode agent) streaming markdown; a language-model
tool whose `prepareInvocation` shows the workbench's own confirmation card ("Allow in this Session" or "Skip"); the tool
result returned into the response. These need a `system: true` extension with API proposals
(`defaultChatParticipant`, `chatParticipantAdditions`, `chatParticipantPrivate`, `chatProvider`,
`languageModelThinkingPart`) and a fixed local entitlement object so the Chat view turns on.

Does not work yet: `response.textEdit` into the editable folder logged `Unable to create file ... that already exists
when overwrite flag is not set` and no Keep or Undo bar appeared. Cause not found within the box; probably the chat
editing session writing a snapshot over the in-memory provider.

Cost: the chat, ai and multi-diff service overrides add about 1.4 MB brotli (3.97 to 5.34 MB).

**Verdict: V6b.** The product agent stays the React `AgentPanel` as a custom view (it already shows plans, patches,
evidence and approvals with CodeSPY's own states). V6a is a viable later extra, not a base: it is heavy, needs API
proposals and a fake entitlement, and its edit path is unproven.

## API gaps and surprises

1. No service override package provides `IMcpService`; the Chat view calls `autostart()`, so a stub service is needed.
2. A page error appears on every boot, with or without chat: `Cannot set properties of undefined (setting
   'initialized')` in the configuration service when a multi-root `.code-workspace` update arrives before the workspace
   is set. The workbench still reaches ready. Needs an upstream report or a single-folder workaround.
3. Workers need a class named `Worker` so Vite bundles them; `monaco-editor` must be aliased to the editor-api package.
4. Product icon themes are font-based: the 10 glyphs needed a generated WOFF (`scripts/build_icons.mjs`).
5. Playwright against the workbench needs hover-then-click on menus and exact-text row selection.

## Go criteria

| # | Criterion | Result |
|---|---|---|
| 1 | CSP and off-origin tests pass, only listed additions | **Pass** with one addition, `'wasm-unsafe-eval'`, which needs owner acceptance |
| 2 | Ready under 3 s, initial download under 4 MB | **Pass narrowly** for the core (0.9 s, 3.97 MB brotli; gzip is 4.43 MB). **Fails** with the chat stack (5.34 MB). Fast 4G not measured |
| 3 | No new serious axe violations | **Fail**: 3 serious on file open (1 unfixable without patching) against 0 in the old shell |
| 4 | Upload and Download on the provider and working | **Pass** |
| 5 | Custom view, editor and terminal backend without patching | **Pass** |

**Overall: no-go as the criteria are written** (they require all five). Two misses are narrow: criterion 3 can be
reduced to one unfixable `nested-interactive` finding on the stock pane header, and criterion 2 passes if the chat stack
stays out. See ADR 0011 (draft) for the options.
