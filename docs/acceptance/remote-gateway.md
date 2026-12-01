# DE-2: session gateway (first slice)

Status: **partial** (2026-11-30). Code: `backend/app/api/remote_gateway.py`, wired in `agent_routes.py` with a
`RemoteTargets` provider (default: none, so every call answers "dev environment unavailable"); capability matrix and
security inventory baseline updated for the three new routes (GET, POST, WebSocket on
`/api/v1/agent-sessions/{id}/remote/{quality}-{commit}/{path}`).

## Verified
- 10 gateway tests against a real upstream server (HTTP and WebSocket, no database): the connection token is added and
  the browser's own `tkn`, cookies, authorisation and CSRF headers are dropped; the server's `Set-Cookie` is removed and a
  redirect loses its token; a POST needs this application's Origin (403 otherwise); a WebSocket from another origin or
  without a session is refused (1008); not signed in or a viewer role gets 404; a missing dev environment gets 409 (4409
  for a socket); a bad version segment 404; an unreachable server 502 with no detail; frames pass both ways (text and
  binary); at most 8 (configurable) sockets per session and the slot is freed on close; an idle socket is closed;
  a body over 8 MiB is refused (413).
- With a real VSCodium 1.143 server in a container (token file, non-root): `GET .../version` and a
  `vscode-remote-resource` file read through the gateway returned 200 with the right content and no token in headers or body.
- Against a database at the current schema: the route-declaration matrix and the write-capability test pass (the terminal
  capability counts as a writing one), plus the API hardening tests.

## Not done (differs from the plan's DE-2)
- No server inside the dev container yet: the image layer with the pinned source-built server, `product.json`, the start,
  health check and restart-with-backoff in the container are not built (the source build needs a Code - OSS clone and at
  least 8 GB of RAM; not started). The 1.143 VSCodium build was used only to test the gateway.
- No `RemoteTargets` implementation (container address plus token file), so the gateway answers 409 in the running app.
- The workbench has not been pointed at the gateway (`remoteAuthority` form, status-bar item, fallback after 30 s).
- A WebSocket through the gateway to the real server was accepted but the VS Code handshake itself was not driven.
- Audit events `remote.connected` / `remote.disconnected` and the rate class `stream` are not wired.
- No Playwright test that searches every browser-visible response for the token; the REH-crash-restart test is not written.

## Source fetch for the server build (2026-11-30)
Code - OSS was fetched shallowly at the workbench library's commit `c4453f8ea430795f941c1b2ff6c9321135a74a02` into
`work/vscode-src` (ignored by git, 445 MB); its `package.json` version is 1.145.2, matching the library. The build was not
started: a Linux server must be built in a Linux container (the native modules must be Linux ones), Docker Desktop here has
4 GB of memory (the build needs about 8 GB), and it needs a base image pull plus the repository's npm dependencies.

## Update: server in the container and a targets provider (2026-11-30)
- **Transport.** The dev container keeps no network, so the server listens on a Unix socket inside it (`--socket-path`) and the
  gateway reaches it through `ExecBridge` (`adapters/sandbox/exec_bridge.py`): a host Unix socket whose every connection starts a
  fixed `docker exec -i ... python3 relay` to that socket. This also works on Docker Desktop for Mac, where a socket on a bind
  mount cannot be used from the host. `RemoteTarget` (now in `app/ports/remote.py`) carries either host and port or a socket path.
- **Start.** `DevContainerSandbox.remote_target(org, session)` mounts the server build read-only at `/opt/vscode-server`, writes a
  fresh connection token through stdin (never an argument), starts the server once per container and waits for its socket.
  `DevContainerTargets` adapts it for the gateway; settings `AGENT_VSCODE_SERVER_DIR` and `AGENT_VSCODE_SERVER_COMMAND`
  (dev-container mode only); `AgentRuntime.remote_targets` and `Ports.agent_remote_targets` carry it to the routes.
  The default server command name (`code-server-oss`) is a guess until the source build is checked.
- **Verified (real Docker, VSCodium 1.143 server in the container):** the server starts, is started once, the container's network
  mode is `none`; a `version` request and a file read through the gateway return the right content and no token appears in
  headers or body (opt-in test `tests/agent/sandbox/test_dev_server.py`, set `CODESPY_REH_DIR`); a Unix-socket upstream works in the
  gateway unit tests (11 tests); all sandbox suites still pass (175 tests with the dev server test).
- **Security:** two new process starters were reviewed and added to the SEC-2 allowlist and the inventory baseline.
- **Still open:** the source-built server (build running), the workbench pointed at the gateway, audit events, the `stream` rate
  class, the Playwright token search, REH crash restart and the status-bar fallback item.

## Update: the workbench through the gateway (2026-12-01)
- `frontend/src/vscode/remote/gatewaySocket.ts`: a WebSocket factory that rewrites the workbench's server address
  (`ws://<authority>/<quality>-<commit>/...`, with the trailing slash the route needs) to the session gateway on this site and drops any
  `tkn`. The workbench holds only a placeholder token (`via-gateway`).
- The gateway replaces the placeholder in the first message of a connection. That message is `{"type":"auth","auth":...}`; the real
  workbench sends it inside its 13-byte frame header (type, id, ack, length), so the gateway parses the frame, swaps the token
  and rewrites the length. Unit tests cover plain text, plain bytes, framed bytes and non-auth first frames (13 gateway tests).
- Verified in the browser (VSCodium 1.143 server in a container, a throwaway no-login gateway `scripts/remote_gateway_dev.py`, the
  spike page with `?gateway=<session id>`): the workbench connected through the gateway, the Explorer listed `/opt/reh`, and the
  terminal ran `ls /opt/reh && echo via-gateway-ok` with the right output. The browser's buffered network log (the tab keeps only the
  latest requests) showed no request containing the real token; a full capture test is still not written.
- Still not run against a real login, a real session or the dev container (the browser test used the standalone gateway and a
  server started by hand), and the product bootstrap does not yet choose the remote workspace.

## Update: status route and the remote-mode building blocks (2026-12-01)
- New `GET /api/v1/agent-sessions/{id}/remote-status` answers `{"state": "ready" | "unavailable"}` (never says why; asking may
  start the server), declared `agent_terminal` in the capability matrix, baseline updated; matrix and write-capability tests pass at the current schema.
- `frontend/src/vscode/remote/remoteMode.ts`: `fetchRemoteState` (30 s timeout counts as unavailable) and `remoteOptions`
  (authority label, placeholder token, the gateway socket factory); 7 frontend unit tests.
- **Not done:** the product bootstrap does not use them yet. Choosing the remote workspace needs: the remote-agent service in the
  service set, a workspace file with the remote `/workspace` folder plus the read-only snapshot folder, the library's terminal
  service without our custom backend in that mode, and the "Dev environment: starting / unavailable" status-bar item. That needs a real
  session with a Docker sandbox behind the API for an end-to-end check (the local demo uses a fake sandbox).

## Update: audit events (2026-12-01)
The gateway records `remote.connected` and `remote.disconnected` (subject: a connection id, detail: seconds open) through an injected
callback; `agent_routes` writes them to the hash-chained audit log in their own transaction. A failing audit store never ends a
connection (tested with a throwing callback). Not tested against the real audit table; the `stream` rate class is still not wired.

## Update: the product bootstrap uses the dev environment (2026-12-01)
- When a session is named, the workbench asks `remote-status` (30 s). `ready`: the workspace folder is `vscode-remote://codespy-dev/workspace`
  (next to the read-only snapshot folder), the remote-agent service is loaded, the library's own terminal replaces ours, the connection goes
  through the gateway with a placeholder token, and the editor's Restricted Mode is off (the container is the boundary). Anything else: the
  built-in providers and terminal, exactly as before. If the server is still starting after 30 s, a status-bar item "Dev environment: still
  starting" offers a retry (reload).
- `scripts/agent_local.py --remote-server host:port --remote-token-file ...` gives every local-demo session a fixed server, for trying this
  without a Docker sandbox.
- **Verified in the browser** against the real local API with a source-built server in a container: the status answered `ready`, the Explorer
  showed the container's `/workspace` (`README.txt`) next to the snapshot folder, the status bar showed the remote, and a bash shell in
  `/workspace` ran a command (`echo remote-shell-ok` came back). **The fallback path** (no server): all 15 connected specs pass.
- Not verified: the Docker dev container as the real backing (the test used a hand-started container with a host folder mounted at
  `/workspace`, not `DevContainerSandbox`); Source Control, Problems and Timeline in remote mode (they still use the built-in workspace
  provider; both reach the same host files in the real sandbox, but this was not exercised); the "still starting" item; an extension
  install or run on the remote host; bundle size (the remote-agent service is now always in the bundle); no Playwright spec for the remote path.

## Update: remote specs, and the server's token leaked into terminal messages (2026-12-01)
- New Playwright suite `frontend/tests/vscode/remote/remote.spec.ts`, run with `REMOTE=1 scripts/vscode_connected_tests.sh` (starts the
  server build from `CODESPY_REH_DIR`, default `work/reh-built-dir`, in a container with a random token and a host folder at `/workspace`,
  and gives every demo session that server): the container's workspace opens beside the snapshot with the remote shown in the status bar and
  no extension-host errors; an edit made in the workbench is saved in the container's folder; a terminal starts a shell in `/workspace` and a
  command it runs writes a file there; the browser's whole traffic (URLs, headers, gateway replies, every WebSocket frame, page and storage) never contains the token.
  4 of 4 pass; the 15 non-remote specs still pass.
- **Finding:** the token test failed at first. The server's remote terminal service sends `{"pid":..,"connectionToken":"<token>"}` to the
  client, so the real token reached the browser. The gateway now replaces the token in every server-to-browser frame with a same-length
  stand-in (so frame lengths stay correct) and turns the stand-in back into the real token in frames from the browser. Unit tests cover text and
  binary frames, the length, and the round trip (19 gateway tests). The terminal still works after the change (spec 3).
- Not covered: the token in HTTP response bodies of files the person wrote themselves, a server that sends the token in a form other than
  the plain string (encoded, split across frames), the real `DevContainerSandbox` as the backing, Source Control and Timeline in remote mode.
