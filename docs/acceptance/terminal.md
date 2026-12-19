# Hosted terminal acceptance (research brief, "Working terminal")

Run: `REMOTE=1 scripts/vscode_connected_tests.sh terminal.spec.ts terminalReattach.spec.ts` (Docker, uv, node, Chrome).

| Check | Result |
|---|---|
| Real shell in the dev-container server: command, output, Ctrl+C, command marks, user `.bashrc`, split, rename, kill | passes in isolation; **flaky as a group**: in two full runs a different test failed each time (command marks, then `.bashrc`), because shells left by earlier tests share the server and `.first()` picks the wrong terminal. Not caused by this work; fix by killing all terminals at the start of each test |
| "Reload Window" keeps the same shell (same process id, same variables) | passes (`terminalReattach.spec.ts`) |
| Browser reload or abrupt tab closure | Passed in local Chrome with the original process ID and exported variable |
| Idle for 20 minutes, then reopen | not run (needs the hosted host; would be the same code path as the line above) |
| Agent commands visible in a read-only agent terminal | `remote/agentTerminals.spec.ts` (exists; not re-run here) |

## Earlier behavior

After a lost tab the shell process **is still alive on the server** (checked by process id), but the new page starts a
fresh shell with none of the old variables. VS Code reattaches processes only when its own shutdown reason is "reload"
(`terminalService.ts`: `_onWillShutdown`, `_shouldReviveProcesses`); a browser unload counts as a quit, so the terminal
layout the server holds is cleared and the old shell is orphaned until the server's grace time ends.

Tried, no effect: `terminal.integrated.enablePersistentSessions: true` with `persistentSessionReviveProcess:
"onExitAndWindowClose"` in the remote configuration defaults. The browser's unload is reported as `ShutdownReason.QUIT`
(`lifecycleService.ts`), so the terminals are disposed and a new page still starts a new shell. Directions left: make the workbench report a
browser unload as a reload (monaco-vscode-api lifecycle); or reattach orphaned shells with the server's session list.
Decide before the hosted alpha: the acceptance line "same shell after reopening" depends on it.

## Second fix attempt (2026-12-10): rewrite the unload reason to "reload"
Idea: the workbench reports a page unload as QUIT, which disposes terminals and clears the saved layout; "Reload Window" reports RELOAD and
works. A small module wrapped `lifecycleService._onWillShutdown.fire` so a connected dev environment reports RELOAD on every unload.
Results over about ten runs: the lost-tab test never passed; the browser-reload test passed in 2 runs and failed in the rest (rewriting the
before-shutdown event as well made it fail every time). Not reliable, and it reaches into a private field of the workbench, so it was
reverted and both tests stay `test.fixme`. The shell itself survives on the server; the open problem is that the new page does not
restore the terminal layout, so the surviving shell is never shown. A dependable fix probably needs the layout saved on every change
(not only at shutdown) and restored by our own code, or a small patch to the workbench build; either is a design step, not a tweak.

## Remote terminal recovery

CodeSPY remembers the persistent terminal ID and shell PID for each visible
remote terminal in the current browser profile. When the same CodeSPY session
opens, the workbench checks the remote terminal backend for surviving orphaned
processes and reattaches matching ones. This restores the live shell in the
existing dev container. Recovery after a 20-minute idle period remains unverified.

All four terminal recovery cases passed in one isolated Chrome run on
2026-12-18. The run covered browser reload, abrupt tab closure, manual attach
after explicit detach, and the workbench's Reload Window command. Each case
confirmed the original process ID and exported shell variable. The disposable
stack was removed after verification.
