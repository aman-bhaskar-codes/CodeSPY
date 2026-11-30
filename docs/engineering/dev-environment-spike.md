# Dev environment spike (DE-0) status

**Partly run (2026-11-30), server side only.** With the owner's approval I downloaded VSCodium REH 1.143.17232 (linux-arm64,
87.4 MB; SHA-256 `d90ce444e4fd...0d355` matches the published `.sha256`) into `work/reh` (ignored by git) and ran it.

What works (verified):
- `bin/codium-server --host 0.0.0.0 --port 8000 --connection-token-file <file> --accept-server-license-terms --without-browser-ui`
  starts as uid 1000 in `codespy-sandbox:dev`, with the server directory mounted read-only and `HOME` on a tmpfs.
  Without a writable `HOME` it logs unhandled "nonexistent file" errors for `~/.vscodium-server/extensions`; set `HOME`.
- `GET /` without the token returns 403. `GET /version` returns the server commit even with a wrong token (200), so the
  gateway must not forward `/version` unauthenticated if the commit is considered private.
- The server's `product.json` commit is `c072cf64...` (VS Code 1.143.1); the workbench library is `c4453f8e...` (1.145.2).
  They differ, as ADR 0014 expected.

Not done: connecting the workbench. That needs `@codingame/monaco-vscode-remote-agent-service-override` (an npm download not
yet approved), and with these commits the server will most likely refuse the client. Opening a `vscode-remote://` folder, a
terminal and `ls`, CSP additions and bundle-size change remain unknown.

## Inventory (code that creates or talks to sandbox containers)
- `backend/app/adapters/sandbox/docker.py` (781 lines): `acquire`, `_exec` (per command), `open_terminal`, `checkpoint`/`restore`,
  `reap`; container flags include network none, read-only root, non-root user, cap-drop, memory and pids limits.
- `backend/app/adapters/sandbox/docker_terminal.py` (206 lines): PTY over `docker exec`, 1 MiB output queue, resize, limits.
- `backend/app/services/agent/terminal.py`: 2 terminals per session, 4 per person, token-bucket rate, metering.
- `backend/app/api/terminal_route.py`: the terminal WebSocket (origin and cookie checks).
- `backend/app/adapters/sandbox/fake.py`, `hosttree.py`, `ports/sandbox.py`: fake shell and the port DE-1 must implement.
- Frontend: `frontend/src/vscode/terminal/backend.ts` (`SimpleTerminalBackend`).

## Next
Owner decides O68 and the download; then run the spike and fill in what works, CSP changes and bundle size. See ADR 0014.
