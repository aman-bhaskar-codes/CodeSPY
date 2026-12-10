# Hosted terminal acceptance (research brief, "Working terminal")

Run: `REMOTE=1 scripts/vscode_connected_tests.sh terminal.spec.ts terminalReattach.spec.ts` (Docker, uv, node, Chrome).

| Check | Result |
|---|---|
| Real shell in the dev-container server: command, output, Ctrl+C, command marks, user `.bashrc`, split, rename, kill | passes in isolation; **flaky as a group**: in two full runs a different test failed each time (command marks, then `.bashrc`), because shells left by earlier tests share the server and `.first()` picks the wrong terminal. Not caused by this work; fix by killing all terminals at the start of each test |
| "Reload Window" keeps the same shell (same process id, same variables) | passes (`terminalReattach.spec.ts`) |
| Browser reload, or a tab lost without a clean shutdown, finds the same shell | **fails: known gap** (both `test.fixme`) |
| Idle for 20 minutes, then reopen | not run (needs the hosted host; would be the same code path as the line above) |
| Agent commands visible in a read-only agent terminal | `remote/agentTerminals.spec.ts` (exists; not re-run here) |

## The gap

After a lost tab the shell process **is still alive on the server** (checked by process id), but the new page starts a
fresh shell with none of the old variables. VS Code reattaches processes only when its own shutdown reason is "reload"
(`terminalService.ts`: `_onWillShutdown`, `_shouldReviveProcesses`); a browser unload counts as a quit, so the terminal
layout the server holds is cleared and the old shell is orphaned until the server's grace time ends.

Tried, no effect: `terminal.integrated.enablePersistentSessions: true` with `persistentSessionReviveProcess:
"onExitAndWindowClose"` in the remote configuration defaults. The browser's unload is reported as `ShutdownReason.QUIT`
(`lifecycleService.ts`), so the terminals are disposed and a new page still starts a new shell. Directions left: make the workbench report a
browser unload as a reload (monaco-vscode-api lifecycle); or reattach orphaned shells with the server's session list.
Decide before the hosted alpha: the acceptance line "same shell after reopening" depends on it.
