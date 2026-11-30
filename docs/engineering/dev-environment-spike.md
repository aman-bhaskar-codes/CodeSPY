# Dev environment spike (DE-0) status

**Not run.** The spike needs a network download of a server build (VSCodium REH 1.143.17232, or a Code - OSS source
checkout), which has not been approved. Nothing about the workbench-to-REH connection, CSP additions or bundle size is known yet.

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
