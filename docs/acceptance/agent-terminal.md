# Acceptance: the interactive terminal (server side)

Scope: a person's own shell in their agent session's sandbox, over a WebSocket. The browser view is not built yet.

## What exists

| Part                                                                                              | Where                                                     |
| ------------------------------------------------------------------------------------------------- | --------------------------------------------------------- |
| `open_terminal` on the sandbox port; a terminal reads and writes raw bytes, resizes and closes   | `backend/app/ports/sandbox.py`, `contracts/workspace.py` |
| Docker: the same hardened container as a command, with a pseudo-terminal (bash, no network, read-only root) | `adapters/sandbox/docker.py`, `docker_terminal.py`        |
| Fake sandbox: an echo shell with the same lifetime and idle limits                                | `adapters/sandbox/fake.py`                                |
| Service: ownership, session not ended, 2 terminals per session and 4 per person, open and close events, files the shell changed recorded as one revision by the person | `services/agent/terminal.py` |
| WebSocket `GET /api/v1/agent-sessions/{id}/terminal?cols=&rows=` (binary: keys and output; text: JSON resize and a final exit frame) | `api/terminal_route.py` |

## Checks

1. In a real container: typing runs in the workspace and the exit code comes back; the window size reaches the shell and follows a resize; Ctrl+C stops a command and the shell carries on; there is no network and the root is read-only; a shell past its lifetime is ended and removed; releasing the sandbox ends its shells; no container is left behind (`tests/agent/sandbox/test_docker_terminal.py`, opt in with `CODESPY_SANDBOX_IMAGE`).
2. Changes made in the shell are recorded as one workspace revision with author `user` when it closes (real container, and the service with the fake).
3. Over a real socket with the real application: the handshake needs this application's origin and a login for a session the person owns; another origin, no origin, no login and an unknown session are refused before any shell starts; a third terminal in a session is refused (close code 4429); a closed one frees its place; a dropped connection ends the shell and records the close; an input frame over 64 KiB ends the connection; an ended session has no terminal (`tests/agent/journey/test_terminal_route.py`).
4. Terminal output is never stored; only `terminal.opened` and `terminal.closed` (with the exit code) are session events.

## Limits

- Docker only; the hosted sandbox tier has its own work.
- A shell lasts at most an hour and ends after 15 idle minutes unless the spec says otherwise (the route uses the defaults).
- The workspace quota applies: a shell that grows the workspace past it is ended.
- A shell started by a person runs without an approval, as the plan says, but it is still the person's own session: an agent turn running at the same time can see files the shell changes, and the hash checks on edits catch the races.
- Reconnecting to the same shell after a dropped connection is not supported; a new connection is a new shell.
- No browser view yet (xterm.js).
