# Acceptance: Find in files and the agent's problems

## What exists

| Part                                                                                          | Where                                                      |
| --------------------------------------------------------------------------------------------- | ---------------------------------------------------------- |
| Find in files (Ctrl+Shift+F): words or exact text over the snapshot's search index, as a bottom panel tab | `frontend/src/features/search/SearchPanel.tsx`             |
| Each match opens its file at the matching line, in the focused editor group                  | `SearchPanel.tsx`, `useOpenFiles.open`                     |
| What the session reported as wrong, listed in the Problems tab                               | `frontend/src/features/agent/problems.ts`, `slots.tsx`     |
| Panel tab and keybinding plumbing                                                             | `useWorkbenchLayout.ts`, `BottomPanel.tsx`, `keybindings.ts` |

Problems listed: failing tests (with file and line), claims the verifier contradicted, tools that timed out, were invalid, unavailable or of unknown outcome, session errors and edit conflicts. A tool the person denied is not a problem.

## Checks

1. Search sends the snapshot's search request with the session's CSRF token, shows the count, and says when the snapshot has no index or nothing matches; a failure is shown as an alert (`SearchPanel.test.tsx`).
2. Ctrl+Shift+F shows the panel and focuses the box; a hit opens its file; axe passes (`tests/e2e/search-panel.spec.ts`).
3. The agent's problem list is derived only from what the session reported (`problems.test.ts`).

## Limits

- Search needs a built index for the snapshot; there is no search over the agent workspace's files (a workspace grep needs a server route that does not exist yet).
- The Problems count in the panel tab and status bar counts only alerts found in the editor area, not the agent's problems.
- Agent problems are not links; they show their path and line as text.
- Contradicted-claim problems depend on the verifier, which is not connected to a real model yet.
