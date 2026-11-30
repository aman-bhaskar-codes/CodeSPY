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
