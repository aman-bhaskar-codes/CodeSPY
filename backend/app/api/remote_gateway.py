# ruff: noqa: E501
"""The session gateway: the only way a browser reaches the VS Code server in a session's dev container (DE-2).

``/api/v1/agent-sessions/{id}/remote/{quality}-{commit}/{path}`` is forwarded over HTTP and WebSocket to the
server in the session's container. The gateway does the checking the server cannot:

* the person is signed in, owns the session (the usual tenant checks) and holds ``agent_terminal``;
* a WebSocket handshake (it carries cookies from any page) and every write must come from this
  application's own origin;
* the server's connection token is added here and never reaches the browser: the browser's cookies,
  authorisation header and any ``tkn`` it sent are dropped, the server's ``Set-Cookie`` and any token
  in a redirect are removed;
* at most ``MAX_SOCKETS`` open WebSockets per session, closed after ``idle_s`` without a frame.

Where the server runs is a ``RemoteTargets`` question: ``None`` means no dev environment is ready, and the
workbench falls back to the built-in providers (HTTP 409, or a close with code 4409).
"""

import asyncio
import contextlib
import json
import re
import time
from collections.abc import Awaitable, Callable
from urllib.parse import parse_qsl, urlencode
from uuid import UUID, uuid4

import httpx
import websockets
from app.domain.errors import PersistenceError
from app.domain.scope import TenantContext
from app.models.agent_tables import agent_sessions
from app.ports.remote import RemoteTarget, RemoteTargets
from app.security.capabilities import Capability, require
from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import JSONResponse, Response, StreamingResponse
from starlette.background import BackgroundTask

MAX_SOCKETS = 8
IDLE_SECONDS = 30 * 60
MAX_REQUEST_BYTES = 8 * 1024 * 1024
CLOSE_REFUSED = 1008
CLOSE_UNAVAILABLE = 4409
VERSION = re.compile(r"^[a-z]+-[0-9a-f]{7,40}$")
HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "content-length",
    "host",
}
# Never forwarded to the server (they identify the person to CodeSPY) or sent back to the browser.
DROP_REQUEST = HOP | {"cookie", "authorization", "origin", "referer", "x-csrf-token", "forwarded"}
DROP_RESPONSE = HOP | {"set-cookie", "set-cookie2"}


def _query(raw: str, token: str) -> str:
    kept = [(k, v) for k, v in parse_qsl(raw, keep_blank_values=True) if k.lower() != "tkn"]
    return urlencode([*kept, ("tkn", token)])


def _stand_in(token: str) -> str:
    """What the browser sees in place of the token: a fixed filler of the same length, so frame lengths stay right."""
    return ("codespy-gateway-" * (len(token) // 16 + 1))[: len(token)]


def _swap(frame: bytes | str, old: str, new: str) -> bytes | str:
    """Replace ``old`` by ``new`` in a frame of either kind (same length, so framing is untouched)."""
    if not old or old == new:
        return frame
    if isinstance(frame, str):
        return frame.replace(old, new) if old in frame else frame
    needle = old.encode()
    return frame.replace(needle, new.encode()) if needle in frame else frame


HEADER = (
    13  # the workbench's connection framing: type (1), id (4), ack (4), length (4), then the data
)


def _auth_body(data: bytes) -> dict[str, object] | None:
    try:
        body = json.loads(data.decode())
    except (ValueError, UnicodeDecodeError):
        return None
    return body if isinstance(body, dict) and body.get("type") == "auth" else None


def _with_server_token(frame: bytes | str, token: str) -> bytes | str:
    """The workbench opens a server connection with an ``{"type": "auth", "auth": <token>}`` message, as
    plain JSON or inside its 13-byte frame header. The browser never holds the real token (it sends a
    placeholder), so the gateway puts the real one in that first message and fixes the frame's length."""
    if not token:
        return frame
    raw = frame.encode() if isinstance(frame, str) else frame
    header = b""
    data = raw
    body = _auth_body(raw)
    if (
        body is None
        and len(raw) > HEADER
        and int.from_bytes(raw[9:HEADER], "big") == len(raw) - HEADER
    ):
        header, data = raw[:HEADER], raw[HEADER:]
        body = _auth_body(data)
    if body is None:
        return frame
    body["auth"] = token
    encoded = json.dumps(body, separators=(",", ":")).encode()
    if header:
        header = header[:9] + len(encoded).to_bytes(4, "big")
    out = header + encoded
    return out.decode() if isinstance(frame, str) else out


def _scrub_location(value: str) -> str:
    """Drop the connection token from a redirect before it can reach the browser."""
    return re.sub(r"([?&])tkn=[^&#]*&?", r"\1", value).rstrip("?&")


def register_remote_gateway(
    app: FastAPI,
    targets: RemoteTargets,
    *,
    resource_context: Callable[..., Awaitable[TenantContext]],
    origin: str | None,
    client: httpx.AsyncClient | None = None,
    max_sockets: int = MAX_SOCKETS,
    idle_s: float = IDLE_SECONDS,
    audit: Callable[[str, TenantContext, UUID, str, dict[str, object]], Awaitable[None]]
    | None = None,
) -> None:
    def new_client(target: RemoteTarget) -> httpx.AsyncClient:
        # One client per request unless one is injected: a client belongs to one event loop.
        return client or httpx.AsyncClient(
            timeout=httpx.Timeout(30.0, connect=5.0),
            follow_redirects=False,
            transport=httpx.AsyncHTTPTransport(uds=target.uds) if target.uds else None,
        )

    sockets: dict[UUID, int] = {}
    base = "/api/v1/agent-sessions/{session_id}/remote/{version}/{path:path}"

    def refused(status: int, code: str) -> JSONResponse:
        return JSONResponse(status_code=status, content={"code": code})

    async def authorize(
        request: Request, session_id: UUID, *, write: bool
    ) -> tuple[TenantContext, RemoteTarget] | JSONResponse:
        try:
            ctx = await resource_context(request, agent_sessions, session_id, write=write)
            require(ctx, Capability.AGENT_TERMINAL)
        except (HTTPException, PersistenceError):
            return refused(404, "resource_unavailable")
        target = await targets.resolve(ctx, session_id)
        if target is None:
            return refused(409, "dev_environment_unavailable")
        return ctx, target

    async def forward(
        request: Request, session_id: UUID, version: str, path: str, write: bool
    ) -> Response:
        if not VERSION.match(version):
            return refused(404, "resource_unavailable")
        if write and (origin is None or request.headers.get("origin") != origin):
            return refused(403, "origin_refused")
        found = await authorize(request, session_id, write=write)
        if isinstance(found, JSONResponse):
            return found
        _, target = found
        body = b""
        if write:
            body = await request.body()
            if len(body) > MAX_REQUEST_BYTES:
                return refused(413, "too_large")
        authority = "server" if target.uds else f"{target.host}:{target.port}"
        # The remote host accepts this resource handler without a product segment.
        # Browser and source-built server can have different quality labels for the same commit.
        upstream_path = path if path == "vscode-remote-resource" else f"{version}/{path}"
        url = f"http://{authority}/{upstream_path}"
        headers = {k: v for k, v in request.headers.items() if k.lower() not in DROP_REQUEST}
        http = new_client(target)
        try:
            upstream = await http.send(
                http.build_request(
                    request.method,
                    url,
                    params=_query(request.url.query, target.token),
                    headers=headers,
                    content=body or None,
                ),
                stream=True,
            )
        except httpx.HTTPError:
            if http is not client:
                await http.aclose()
            return refused(502, "dev_environment_unreachable")

        async def close() -> None:
            await upstream.aclose()
            if http is not client:
                await http.aclose()

        out = {k: v for k, v in upstream.headers.items() if k.lower() not in DROP_RESPONSE}
        if "location" in out:
            out["location"] = _scrub_location(out["location"])
        return StreamingResponse(
            upstream.aiter_raw(),
            status_code=upstream.status_code,
            headers=out,
            background=BackgroundTask(close),
        )

    @app.get("/api/v1/agent-sessions/{session_id}/remote-status")
    async def remote_status(request: Request, session_id: UUID) -> JSONResponse:
        """Whether a dev environment (the server) is ready for this session; asking may start it."""
        found = await authorize(request, session_id, write=False)
        if isinstance(found, JSONResponse):
            return JSONResponse({"state": "unavailable"})
        return JSONResponse({"state": "ready"})

    @app.get(base)
    async def remote_get(request: Request, session_id: UUID, version: str, path: str) -> Response:
        return await forward(request, session_id, version, path, write=False)

    @app.post(base)
    async def remote_post(request: Request, session_id: UUID, version: str, path: str) -> Response:
        return await forward(request, session_id, version, path, write=True)

    @app.websocket(base)
    async def remote_socket(ws: WebSocket, session_id: UUID, version: str, path: str) -> None:
        if (origin is not None and ws.headers.get("origin") != origin) or not VERSION.match(
            version
        ):
            await ws.close(code=CLOSE_REFUSED)
            return
        handshake = Request({**ws.scope, "type": "http", "method": "GET"})
        found = await authorize(handshake, session_id, write=True)
        if isinstance(found, JSONResponse):
            await ws.close(code=CLOSE_UNAVAILABLE if found.status_code == 409 else CLOSE_REFUSED)
            return
        ctx, target = found
        if sockets.get(session_id, 0) >= max_sockets:
            await ws.close(code=4429)
            return
        sockets[session_id] = sockets.get(session_id, 0) + 1
        try:
            query = _query(ws.url.query, target.token)
            authority = "server" if target.uds else f"{target.host}:{target.port}"
            uri = f"ws://{authority}/{version}/{path}?{query}"
            try:
                if target.uds:
                    upstream = await websockets.unix_connect(
                        target.uds, uri, max_size=16 * 1024 * 1024, open_timeout=10
                    )
                else:
                    upstream = await websockets.connect(
                        uri, max_size=16 * 1024 * 1024, open_timeout=10, subprotocols=None
                    )
            except (OSError, websockets.WebSocketException, TimeoutError):
                await ws.close(code=CLOSE_UNAVAILABLE)
                return
            await ws.accept()
            connection = uuid4().hex[:12]
            opened = time.monotonic()
            await _audit(audit, "remote.connected", ctx, session_id, connection, {})
            try:
                with contextlib.suppress(asyncio.CancelledError):
                    await _pump(ws, upstream, idle_s, target.token)
            finally:
                await _audit(
                    audit,
                    "remote.disconnected",
                    ctx,
                    session_id,
                    connection,
                    {"seconds": round(time.monotonic() - opened)},
                )
        finally:
            sockets[session_id] -= 1
            if sockets[session_id] <= 0:
                sockets.pop(session_id, None)


async def _audit(
    audit: Callable[[str, TenantContext, UUID, str, dict[str, object]], Awaitable[None]] | None,
    kind: str,
    ctx: TenantContext,
    session_id: UUID,
    subject: str,
    detail: dict[str, object],
) -> None:
    """Record a connection event; a failure to record never ends the connection or hides an error."""
    if audit is None:
        return
    with contextlib.suppress(Exception):
        await audit(kind, ctx, session_id, subject, detail)


async def _pump(
    ws: WebSocket, upstream: websockets.ClientConnection, idle_s: float, token: str = ""
) -> None:
    """Copy frames both ways until either side closes or nothing moves for ``idle_s``."""
    activity = asyncio.Event()

    async def to_server() -> None:
        first = True
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                return
            activity.set()
            data = message.get("bytes")
            payload: bytes | str = data if data is not None else (message.get("text") or "")
            if first:
                first = False
                payload = _with_server_token(payload, token)
            # a stand-in the browser was given comes back as the real token for the server
            await upstream.send(_swap(payload, _stand_in(token), token))

    async def to_browser() -> None:
        async for frame in upstream:
            activity.set()
            # the server's own messages may carry its token (its terminal service does): the browser never sees it
            frame = _swap(frame, token, _stand_in(token))
            if isinstance(frame, bytes):
                await ws.send_bytes(frame)
            else:
                await ws.send_text(frame)

    async def watchdog() -> None:
        while True:
            activity.clear()
            try:
                await asyncio.wait_for(activity.wait(), timeout=idle_s)
            except TimeoutError:
                return

    tasks = [asyncio.create_task(c()) for c in (to_server, to_browser, watchdog)]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        with contextlib.suppress(Exception):
            await upstream.close()
        with contextlib.suppress(Exception):
            await ws.close()


__all__ = ["register_remote_gateway"]
