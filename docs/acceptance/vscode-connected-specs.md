# Connected workbench specs (plan section 19, connected layer)

Run: `scripts/vscode_connected_tests.sh [playwright args]` (needs Docker, uv, node, Chrome). It recreates the disposable
PostgreSQL, starts the local API with the scripted demo agent (`scripts/agent_local.py`) and the workbench dev server on
5173, runs `frontend/tests/vscode/connected/*.spec.ts`, then stops everything.

Result on 2026-11-30: **15 of 15 pass** (about 2 minutes).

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
