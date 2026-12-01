# DE-3 (fallback terminal part): signals, resize, defaults

Status: **partial** (2026-11-30). The VS Code terminal in the server (the main part of DE-3) depends on DE-2 and is not built.

Built for the existing WebSocket terminal (`frontend/src/vscode/terminal/`):
- `sendSignal` now works for the signals a keyboard can send: SIGINT, SIGQUIT and SIGTSTP are written as Ctrl+C, Ctrl+\ and Ctrl+Z,
  which the shell's terminal driver turns into the signal for the foreground process. No server change was needed. Other signals are ignored.
- Resize messages are debounced (100 ms) so dragging the panel sends one.
- Workbench defaults: scrollback 10,000 lines, default Linux profile `bash`.

Verified: unit tests for the key mapping and the debounce (3 tests); type check clean. Not verified live in the browser against a shell
(the live check needs the local stack); no Playwright terminal spec was added for Ctrl+C.

Not done from the plan's DE-3: shell integration scripts, agent terminals (`Agent: <command>` pseudoterminals), zsh/sh profiles,
persistent sessions, accessibility tests, the Playwright terminal suite beyond the connected echo test.

## Update: terminal parity in the dev environment, and agent terminals (2026-12-01)
Spec `frontend/tests/vscode/remote/terminal.spec.ts` (real container, `REMOTE=1 scripts/vscode_connected_tests.sh`):
- **Ctrl+C** stops a running command (a `sleep` is seen running in the container, then the shell takes the next line, and the interrupted command's follow-up never ran). Passes.
- **Command marks:** the server's shell integration marks a finished `true` as success and `false` as error (one of each; the line waiting for input has an "incomplete" mark of its own). Passes.
- **A person's own `.bashrc`** (an echo, an alias, an exported variable) is read, works, and does not stop the command marks. Passes.
- **Split, rename, kill** of terminals. Passes.
- **Reload and history:** after a page reload the shell with our marker line did not come back. The server's older shells from earlier tests did come back with their text, so persistence works in part; why the newest one is
  missing was not found. The spec is marked `fixme`, not passing. The plan's "reload and the terminal reconnects with its history" is **not** met.

**Agent terminals** (`src/vscode/terminal/agentTerminals.ts`, `agentTerminalText.ts`): each `run_command` and `run_tests` the agent runs appears as a terminal named `Agent: <command>` that streams its standard output, its standard error in red,
and ends with the outcome the agent reported (`[ok] ...`). It is an embedder terminal with no input, so it is read-only (a test types into it and nothing happens). It is built from the session's own events (the same text as the Command Output view), nothing
is run from it, and a finished one stays open until the person closes it (not closed automatically as the plan says, so the output can be read). Output written before the terminal is ready is held and written when it opens. 4 unit tests and
`agentTerminals.spec.ts` (the demo agent's script produces the terminal and its output).

Not done from the plan's DE-3: zsh and sh profiles, shell integration checked for zsh, accessibility (axe) and keyboard-only checks, two tabs on one terminal and browser-crash reconnect, a "cwd in the tab" check, the terminal settings
`enablePersistentSessions` and GPU `auto` (only scrollback 10,000 and the bash profile were set).
