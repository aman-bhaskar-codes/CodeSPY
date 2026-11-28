# Acceptance: the terminal panel

Server side: [agent terminal](agent-terminal.md).

## What exists

| Part                                                                                          | Where                                                       |
| --------------------------------------------------------------------------------------------- | ----------------------------------------------------------- |
| xterm.js 6.0.0 and its fit add-on (pinned, bundled locally, loaded on first use)              | `frontend/package.json`, `src/features/terminal/TerminalView.tsx` |
| WebSocket client: keys as bytes, resize as JSON, exit message, explained closes, keys typed while connecting are kept | `src/features/terminal/terminalConnection.ts` |
| Terminal tab in the bottom panel (Ctrl/Cmd+Backtick): several terminals as tabs, owner shown, clear, copy selection, kill, close | `terminal/TerminalPanel.tsx`, `WorkspaceShell.tsx`, `BottomPanel.tsx` |
| Terminals stay running when another panel view shows or the panel is closed                    | `BottomPanel.tsx` (`keepMounted`, `hidden`)                |
| Dev proxy forwards WebSockets to the API                                                       | `frontend/vite.config.ts`                                  |

## Checks

1. Connection unit tests: URL, output, keys, resize, exit, explained closes (refused, too many terminals, lost), no sending when not open (`terminalConnection.test.ts`).
2. Panel unit tests: tabs up to the server's limit of two, owner, kill, ended state and close, limit and error messages, clear, copy only with a selection (`TerminalPanel.test.tsx`).
3. Browser, with a stand-in socket: typing reaches the shell and output shows, the shell survives switching panel views and closing and reopening the panel, F6 leaves the terminal, exit status is shown, a second terminal is its own shell, a third is refused, Kill ends one; axe passes (`tests/e2e/terminal.spec.ts`).
4. Browser against the real API with the local runtime: the proxy, login cookie and origin check let the terminal open, keys echo, and the exit status comes back (`tests/e2e/agent-connected-terminal.spec.ts`; run as described in `agent-connected.spec.ts`).

## Limits

- Owner is always "you": the agent runs commands through its own tools, not terminals.
- A dropped connection ends the shell; there is no reconnect to the same shell.
- Output is not kept anywhere: closing the tab loses the scrollback.
- The terminal needs a session; it appears with the agent panel.
- Screen reader mode is on, which is slower with very fast output.
- The Docker shell is covered by the backend tests; the browser tests ran against the local runtime's echo shell.
