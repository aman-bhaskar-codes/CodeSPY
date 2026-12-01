# Acceptance: evidence in the workbench

## What exists

| Part                                                                                                   | Where                                                         |
| ------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------- |
| One claim chip everywhere: kind, verifier verdict as a word and an icon, text, the source it cites      | `frontend/src/features/agent/panel/ClaimChip.tsx`             |
| Evidence tab in the bottom panel: all claims of the session grouped by kind, unknowns listed, contradicted first | `panel/EvidenceView.tsx`, `slots.tsx`, `WorkspaceShell.tsx` |
| Gutter marks for claims that cite a file: a check mark, a question mark or a cross (verified, unverified, contradicted) with the claim on hover; the same as words in the plain-lines fallback; a list of the claims about the open file that jumps to their line | `features/source/evidenceMarkers.ts`, `panel/markers.ts`, `MonacoView.tsx`, `SourceTable.tsx`, `SourceEditor.tsx` |
| A cited source range opens the snapshot file at that line, resolved by path through the inventory       | `panel/openSource.ts`, `features/explorer/resolveFile.ts`, `App.tsx` |

## Checks

1. A claim without a verdict reads "unverified", a contradicted one "contradicted"; neither can read "verified" (`evidence.test.tsx`).
2. Every claim kind appears in the Evidence tab, including unknowns; contradicted claims sort first (`evidence.test.tsx`).
3. A cited path is a button that opens the file at its line when a snapshot is open, and plain text otherwise; the path is found in already loaded explorer pages or by paging the inventory (`resolveFile.test.ts`).
4. The scripted session shows its two claims with verdicts and the cited path, the Evidence tab opens, and axe passes in every state (`tests/e2e/agent-slice.spec.ts`).

## Limits

- Only source-range citations can be opened. Tool results, report facts and byte ranges show as text; report and binary views do not exist yet.
- The line numbers are the ones the agent saw in the workspace; if the agent or a person has edited the file, the snapshot's line may differ.
- Gutter marks are shown for source-range citations only, at the first cited line, and are tested as data and as plain lines (unit tests); the Monaco glyphs themselves are not covered by a browser test.
- Verdicts come from the verifier; with the scripted agent they are scripted, and no real model is connected.
