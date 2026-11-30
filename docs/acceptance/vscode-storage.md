# VSC-13: browser storage scrub with a real session

Status: **done for what it can check** (local API with the scripted demo agent). The allowlisted storage and `files.hotExit: off` were built in VSC-1; this phase adds the scrub test the plan asks for, run after the whole agent script.

## The test (`frontend/tests/vscode/storage-session.mjs`, `npm run test:vscode:storage`)
Drives a real Chrome through: sign in, create an agent session, open the workbench on it, open a file and type a marker into it (autosaved to the workspace), search for a marker, send the agent a prompt with a marker, review and apply its patch, allow its
test run and wait for "All the tests pass", then reload. It then reads **every** `localStorage` key, `sessionStorage` key, Cache Storage entry and IndexedDB record and looks for: the typed marker, the search marker, the prompt marker and the prompt text, source lines from the patch (before and
after), file contents, the agent's reply text and the test output. It exits non-zero on any hit. `CONTROL=1` plants one of the markers first, and the test then fails as it must (checked: exit 1, the planted entry named).

## Result (2026-12-01)
No hit. What the browser holds after the full run: `localStorage` keys `codespy.shell`, `codespy.state.application`, `codespy.state.workspace` (the allowlisted layout state), `DefaultOverridesCacheExists` and `monaco-parts-splash` (colours for the splash); nothing in `sessionStorage` or Cache Storage;
IndexedDB holding VS Code's log files (`window`, `network`, `terminal`, `views` and extension host logs), the user's `settings.json` and `keybindings.json`, cached configuration, the workspace's `meta.json` and one storage-marker row. There are no untitled-file or hot exit backups and no editor view state.

## Notes and limits
- The test needed a file the demo agent's patch does not touch: typing into `tokens.py` made the patch collide with the edit and the agent proposed nothing. It types into `pyproject.toml`.
- The user's settings and keybindings are in IndexedDB as VS Code's own user files, and are also on the server since VSC-10; they hold the person's settings text (checked by the server for secret-looking names), not source.
- The log files persist in IndexedDB. They did not contain any marker, but they are VS Code's own and unreviewed; log level is Warning. Turning them off or moving them to memory is not done.
- The plan allows editor view state (cursor, scroll) keyed by URI; none is persisted today, so a reload does not restore the cursor.
- It was run against the scripted demo agent, not a real model with long output; the markers are short strings, so a leak of a transformed or truncated form would not be caught.
- It needs Chrome (`channel: "chrome"`), the local API and the dev server running; it is not wired into CI.
