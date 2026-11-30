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
