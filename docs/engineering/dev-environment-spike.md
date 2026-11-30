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

Workbench connection (verified in the browser, 2026-11-30): with `@codingame/monaco-vscode-remote-agent-service-override`
40.1.1 added and a spike page (`frontend/spike-remote.html`, `src/vscode/spike/remote.ts`, not part of the product), the
workbench connected to the server at `127.0.0.1:18000` with the connection token, opened `vscode-remote:///opt/reh` (the
Explorer listed the server's files, the status bar showed the remote), and the Terminal panel ran a shell in the container:
`ls /opt/reh && echo spike-ok` printed the listing and `spike-ok`.

Caveats:
- I set the client's `productConfiguration.commit` to the server's commit (`c072cf64...`) to make them agree. A run without
  that override was not tried, so whether the server refuses a differing commit is unknown.
- Even so, the client (1.145.2) and server (1.143.1) differ, and the console showed extension-host errors ("Unknown method
  $initializeWorkspace on actor ExtHostPower", "Cannot read properties of undefined (reading 'sid')"). Folders and the
  terminal worked; extensions on the remote host cannot be trusted until versions match. This supports ADR 0014: build the
  server at the library's commit, or pin the library to 1.143.
- The remote terminal comes from the server's pty host, with the library's terminal service and no custom backend.
- CSP additions and the bundle-size change were not measured. Only the dev server was used; no gateway, so token and origin
  checks of the future session gateway are untested.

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
