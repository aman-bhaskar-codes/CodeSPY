# DE-8: ports and preview (first slice)

## Live Preview in the Workbench

Start a dev server in the session terminal, select **Live preview** in the Agent panel, then enter its port and optional path. The preview opens to the side of the active editor. A successful save of a text file in the workspace reloads the selected preview address. The toolbar also has a manual Refresh button and a Refresh on save switch.

The embedded page uses the existing session-owned preview origin. Configure the preview server's `embed_origin` with the Workbench origin to enable embedding. The gateway adds a frame policy for that origin and issues a partitioned preview cookie. Existing browser-tab links keep their own cookie flow. Hosted wiring requires HTTPS for the preview origin and a Workbench frame policy that allows the preview host.

### Agent build and preview

In an Act-mode dev workspace, select **Build and preview** before sending a project request. This enables a dedicated launch tool for the turn. The agent creates a static app under `public/`, requests approval for edits and launch, and starts a Python server on the container loopback at port 3000. The IDE receives the startup result, shows it in the Agent terminal, and opens the side preview after an HTTP readiness check. The server runs in the dev sandbox until stopped or the sandbox is released.

Choose **Full stack** to build a Python standard-library backend and a browser frontend. The backend entry point is `server.py` and listens on container loopback port 8001. The frontend serves `public/` on port 3000 and forwards GET and POST requests under `/api/` to the backend. The launcher checks the frontend and the API through the frontend before opening the preview. The Agent terminal shows both startup results. SQLite can keep data in the workspace.

When the browser action image is configured, the agent can run approved browser batches after launch. The isolated Chromium renderer receives the preview HTML, and GET and POST requests under `/api/` go through a bounded bridge to the same session preview. The agent receives the first failed assertion and the visible page text, so it can prepare a repair for approval and rerun the checks. External browser requests remain blocked. Frontend saves take effect on the next batch. Saving a change to server.py restarts the backend automatically.

Status: **partial** (2026-12-01). Code: `backend/app/services/preview.py` (signed codes and cookies), `backend/app/api/preview_app.py` (the preview server),
`backend/app/api/preview_link_route.py` (API), `DevContainerSandbox.port_target` and `exec_bridge.py` (container port to host socket),
`frontend/src/vscode/remote/previewLinks.ts` (Ports view and link opening), `scripts/agent_local.py --preview-container/--preview-port`.

## How it works
- A person's dev server (a program listening on the container's loopback, port 1024 to 65535) is served on **its own origin**, `<12 hex of the session id>-<port>.<preview domain>`
  (locally `*.localhost`, which browsers send to loopback), never on the app's origin. The dev container has no network, so each connection goes through
  `docker exec -i <container> python3 relay tcp:<port>` behind a host Unix socket; nothing listens on a host port for the dev server.
- **Access:** `POST /api/v1/agent-sessions/{id}/ports/{port}/preview-link` (session owner with the terminal capability) returns a link with a **one-time code** (HMAC-signed, 60 s,
  bound to organisation, session, port and person). The preview origin trades it once for an **HttpOnly, SameSite=Lax cookie** (1 h, bound to session and port, HMAC-signed).
  The app's own cookies are never sent to that origin (a different host); the preview cookie is never forwarded to the dev server, whose own cookies and headers pass through.
  Responses get `Cross-Origin-Resource-Policy: same-origin` and `Referrer-Policy: no-referrer`. WebSockets (HMR) need the cookie and the preview origin as `Origin`.
- **Ports view:** with a dev environment the workbench now has the Ports view (a tunnel provider that offers ports from 1024 up, private only). A forwarded port is shown as a stable address on
  the app's own site, `.../ports/<port>/open[/path]`, with no credential in it; following it makes the one-time link and redirects the browser to the preview origin. That route answers only a
  navigation from this site or typed in (`Sec-Fetch-Site` same-origin or none), so another site cannot make a visitor open a port. (The first version put the code in the shown address; the
  workbench resolves addresses for display as well as for opening, so it was dead after a minute. Found in the browser, fixed.)
- A port nothing listens on, or a session with no running container, gets a 502 page that says so; a missing, used, expired, forged or wrongly bound link gets a 403 page; no cookie gets a 401 page.

## Verified
- 7 preview-server tests (real upstream on a Unix socket): link opens once and sets the cookie flags; the dev server sees its own cookies but never ours; a code works once and only for its
  session and port, expires, cannot be forged, a cookie is not a code and the reverse; a cookie works only on its own host and for one hour; privileged ports and non-preview hosts are refused,
  unsafe `next` targets fall back to `/`; 502 pages; WebSockets need the cookie and the preview origin. Link and signer unit tests (key length, grant fields).
- Real container (`test_preview_container.py`): a `python3 -m http.server` in a dev container is served through the preview server behind the link; a closed port says so; the cookie for one port does
  not open another; ports below 1024 and other sessions' containers are unreachable; release closes the bridge.
- 12 frontend unit tests (loopback detection, resolver output holds no credential, ports provider).
- Playwright, `REMOTE=1 scripts/vscode_connected_tests.sh` with a dev server started in the container: the Ports view appears and a forwarded port shows the stable address; a cross-site request to the
  open route is refused and a same-site one redirects with the landing page kept; a real navigation shows the dev server on a different `.localhost` origin; a fresh browser sees only the
  `cs_preview` cookie (HttpOnly, Lax), none of the app's; the same link replayed elsewhere is refused; a stranger cannot make a link; port 80 is 422; port 3999 gives the 502 page. 8 of 8 remote specs pass; the 15 original specs and
  the sandbox suite (163 tests), security suite and gateway/preview tests (138) pass.

## Not done
- **Hosted:** no real domain, TLS or `Secure` cookie wiring (the option exists, default off), no wildcard routing or preview gateway service; only the local `*.localhost` form is exercised. The shared signing key
  is generated per run in the local script; a settings entry and key rotation are not built.
- **Port detection:** the Ports view started empty in the test (no automatic listing of the program the person started); the person forwards a port by hand. Why the server's candidate list did not appear
  was not found. The plan's "port detection is the server's" is therefore **not** met yet.
- Port visibility is private only (no "share with org"); no per-port CORP setting; no Simple Browser handling; "Open in Browser" from the view's context menu was not clicked (the address it uses was followed directly).
- The API route for links has no database-backed route test (only the Playwright path covers it with a real login); the preview app is not yet started by any real API process (only `agent_local.py`).
- Used codes are remembered per process; a preview server restart forgets them within their 60 s window.
