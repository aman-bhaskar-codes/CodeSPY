# Connected workbench specs (plan section 19, connected layer)

Run: `scripts/vscode_connected_tests.sh [playwright args]` (needs Docker, uv, node, Chrome). It recreates the disposable
PostgreSQL, starts the local API with the scripted demo agent (`scripts/agent_local.py`) and the workbench dev server on
5173, runs `frontend/tests/vscode/connected/*.spec.ts`, then stops everything.

Result on 2026-11-30: **15 of 15 pass** (about 2 minutes).

MVP baseline on 2026-12-12 at `09c75a6`: **15 of 15 passed** in 2.3 minutes against a separate local Docker stack.
The first run passed 11 of 15. Vite denied assets from the symlinked dependency directory and reloaded pages when
Playwright wrote traces. The temporary checkout allowed the resolved dependency directory and ignored Playwright output.
All four failing specs passed on a focused rerun before the full suite passed. The setup used the scripted demo agent.

| Spec | What it proves against the live server |
|---|---|
| files | Explorer lists the workspace; an editor change is saved to the server; a file changed by another writer while the editor has unsaved edits gives VS Code's Compare/Overwrite flow and nothing is overwritten until Overwrite; another writer's new file appears without refresh; New File, Rename and Delete reach the server; folders expand |
| search | Search in Files finds lines in the right files; no match says so; Quick Open finds `tokens.py` from `tokpy` |
| agent | the whole agent script runs (patch, hunk review, approval, tests) and the fix lands on the server; Source Control lists the changes and opens a diff against the snapshot; Timeline offers the checkpoint restore; a failing test run shows in Problems and the passing run clears it |
| terminal | keystrokes echo from the session shell; with no session the terminal says to open one |
| settings | a setting stored on the server changes the editor (font size 21) |

Changes made for this: the local demo runtime now has generous session and terminal allowances (production defaults
unchanged; the demo's 10 sessions an hour refused the 11th spec).

Not covered: the other connected suites in the plan (Findings, Investigations, Architecture, report editors: need scan
runs the local demo cannot make), accessibility and visual-regression layers, cross-browser (Chrome only), CI wiring
(the suite is not run in CI), real Docker sandbox terminal. Specs rely on VS Code's DOM (menu items, aria labels), so a
monaco-vscode-api upgrade may need selector changes.

## Isolated connected launcher

The connected launcher now provisions the dedicated `codespy-connected-tests`
PostgreSQL project on loopback port 56433. It creates the remote test container
with a unique name and removes it by the ID returned at creation. The database
cleanup checks project membership, the generated ownership marker, and loopback
binding before removing the disposable project. Per-run logs and browser
artifacts are kept under `work/connected.*`.

Seven database destination guard tests passed. The remote workspace Chrome smoke
passed with the isolated launcher. The existing PostgreSQL and LocalStack
containers retained their original IDs and stopped state after the run.
All four Ports view tests also passed with the isolated launcher, including the
one-time preview link and session ownership checks.
