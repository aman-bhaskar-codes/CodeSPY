# ruff: noqa: E501
"""The preview server (DE-8): a person's dev server, on its own origin, behind a signed one-time link.

Requests come to ``<session>-<port>.<preview domain>``. The first visit carries a one-time code (``/__codespy/enter?code=...``) made by the API for
the session's owner; the server trades it for an HttpOnly cookie bound to that session and port. After that every request, WebSocket included,
needs the cookie, and goes to the port on the container's loopback through the container's bridge (nothing listens on the host's network).
This origin never receives the application's cookies; the preview cookie is never passed on to the dev server; and the dev server's own cookies
and headers pass through untouched, apart from the added ``Cross-Origin-Resource-Policy: same-origin`` (private by default) and ``Referrer-Policy``.
A port nothing listens on answers a 502 page that says so.
"""

import asyncio
import contextlib
import re
import time
from collections.abc import Callable
from typing import Protocol
from urllib.parse import quote, urlsplit
from uuid import UUID

import httpx
import websockets
from app.api.remote_gateway import DROP_REQUEST, DROP_RESPONSE, _pump
from app.ports.remote import RemoteTarget
from app.services.preview import COOKIE_NAME, COOKIE_SECONDS, PreviewGrant, PreviewSigner, short_id
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import HTMLResponse, RedirectResponse, Response, StreamingResponse
from starlette.background import BackgroundTask
from starlette.middleware.base import RequestResponseEndpoint

HOST = re.compile(r"^([0-9a-f]{12})-(\d{1,5})\.(.+)$")
METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
IDLE_SECONDS = 30 * 60
CLOSE_REFUSED = 1008
CLOSE_UNAVAILABLE = 4409
EMBED_COOKIE = "__Host-cs_preview_embed"


class PortTargets(Protocol):
    async def port_target(self, org: UUID, session: UUID, port: int) -> RemoteTarget | None: ...


def _page(status: int, title: str, text: str) -> HTMLResponse:
    body = (
        f"<!doctype html><meta charset=utf-8><title>{title}</title>"
        '<body style="font:16px system-ui;margin:12vh auto;max-width:34rem;padding:0 1rem">'
        f"<h1 style='font-size:1.3rem'>{title}</h1><p>{text}</p>"
    )
    return HTMLResponse(
        body,
        status_code=status,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


def _without_cookie(header: str, name: str) -> str:
    kept = [c for c in (p.strip() for p in header.split(";")) if c and c.split("=", 1)[0] != name]
    return "; ".join(kept)


def create_preview_app(
    signer: PreviewSigner,
    targets: PortTargets,
    *,
    domain: str,
    secure_cookie: bool = False,
    embed_origin: str | None = None,
    now: Callable[[], float] = time.time,
    idle_s: float = IDLE_SECONDS,
) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    used: dict[str, float] = {}  # one-time codes already traded, until they would have expired
    if embed_origin and not re.fullmatch(r"https?://[a-zA-Z0-9.-]+(?::[0-9]+)?", embed_origin):
        raise ValueError("preview embed_origin must be a single HTTP origin")
    if (
        embed_origin
        and not secure_cookie
        and (
            domain != "localhost"
            or urlsplit(embed_origin).hostname not in {"localhost", "127.0.0.1"}
        )
    ):
        raise ValueError("embedded previews require HTTPS outside local development")
    frame_policy = f"frame-ancestors {embed_origin}" if embed_origin else "frame-ancestors 'none'"

    @app.middleware("http")
    async def restrict_embedding(request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        response.headers.append("Content-Security-Policy", frame_policy)
        return response

    def parse_host(host: str | None) -> tuple[str, int] | None:
        match = HOST.match((host or "").split(":")[0].lower())
        if match is None or match.group(3) != domain.lower():
            return None
        port = int(match.group(2))
        return (match.group(1), port) if 1024 <= port <= 65535 else None

    def grant_from_cookie(cookies: dict[str, str], host: tuple[str, int]) -> PreviewGrant | None:
        token = cookies.get(EMBED_COOKIE) if embed_origin else None
        grant = signer.read_cookie(token or cookies.get(COOKIE_NAME, ""))
        if grant is None or short_id(grant.session) != host[0] or grant.port != host[1]:
            return None
        return grant

    async def enter(request: Request, host: tuple[str, int]) -> Response:
        embedded = request.headers.get("sec-fetch-dest") == "iframe"
        if embedded and not embed_origin:
            return _page(403, "Embedded preview unavailable", "Open this port in a browser tab.")
        grant = signer.read_code(request.query_params.get("code", ""))
        for jti, expires in list(used.items()):
            if expires < now():
                del used[jti]
        if (
            grant is None
            or short_id(grant.session) != host[0]
            or grant.port != host[1]
            or grant.jti in used
        ):
            return _page(
                403,
                "This link no longer works",
                "Links open once and expire after a minute. Open the port again from the workbench's Ports view.",
            )
        used[grant.jti] = grant.expires
        target = request.query_params.get("next", "/")
        if not target.startswith("/") or target.startswith("//") or "\\" in target:
            target = "/"
        response = RedirectResponse(quote(target, safe="/?&=%#:@+,;~"), status_code=303)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.set_cookie(
            EMBED_COOKIE if embedded else COOKIE_NAME,
            signer.cookie(grant),
            max_age=COOKIE_SECONDS,
            httponly=True,
            samesite="none" if embedded else "lax",
            secure=embedded or secure_cookie,
            path="/",
        )
        if embedded:
            # Starlette delegates Partitioned to Python 3.14's cookie implementation.
            response.headers["Set-Cookie"] += "; Partitioned"
        return response

    @app.api_route("/{path:path}", methods=METHODS)
    async def preview(request: Request, path: str) -> Response:
        host = parse_host(request.headers.get("host"))
        if host is None:
            return _page(404, "Not found", "This address is not a preview address.")
        if request.url.path == "/__codespy/enter":
            return await enter(request, host)
        grant = grant_from_cookie(request.cookies, host)
        if grant is None:
            return _page(
                401,
                "Open this from the workbench",
                "This preview needs a link from the workbench's Ports view (right-click a port, Open in Browser).",
            )
        target = await targets.port_target(grant.org, grant.session, grant.port)
        if target is None or not target.uds:
            return _page(
                502,
                "The dev environment is not running",
                "Start the session's dev environment, then reload this page.",
            )
        headers = {
            k: v
            for k, v in request.headers.items()
            if k.lower() not in DROP_REQUEST - {"cookie", "authorization", "origin", "referer"}
        }
        if "cookie" in headers:
            rest = _without_cookie(_without_cookie(headers["cookie"], COOKIE_NAME), EMBED_COOKIE)
            if rest:
                headers["cookie"] = rest
            else:
                del headers["cookie"]
        headers["host"] = f"localhost:{grant.port}"
        headers["x-forwarded-host"] = request.headers.get("host", "")
        headers["x-forwarded-proto"] = request.url.scheme
        body = await request.body()
        client = httpx.AsyncClient(
            transport=httpx.AsyncHTTPTransport(uds=target.uds),
            timeout=httpx.Timeout(60.0, connect=5.0),
            follow_redirects=False,
        )
        try:
            upstream = await client.send(
                client.build_request(
                    request.method,
                    f"http://server{request.url.path}",
                    params=request.url.query.encode() if request.url.query else None,
                    headers=headers,
                    content=body or None,
                ),
                stream=True,
            )
        except httpx.HTTPError:
            await client.aclose()
            return _page(
                502,
                f"Nothing is answering on port {grant.port}",
                f"The dev environment is running, but no program answered on port {grant.port}. Start your dev server, then reload.",
            )

        async def close() -> None:
            await upstream.aclose()
            await client.aclose()

        out = [
            (k, v)
            for k, v in upstream.headers.multi_items()
            if k.lower() not in DROP_RESPONSE or k.lower() in ("set-cookie",)
        ]
        response = StreamingResponse(
            upstream.aiter_raw(), status_code=upstream.status_code, background=BackgroundTask(close)
        )
        response.raw_headers = [
            (k.lower().encode(), v.encode()) for k, v in out if k.lower() != "content-length"
        ]
        response.headers.setdefault("cross-origin-resource-policy", "same-origin")
        response.headers.setdefault("referrer-policy", "no-referrer")
        if EMBED_COOKIE in request.cookies:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.websocket("/{path:path}")
    async def preview_socket(ws: WebSocket, path: str) -> None:
        host = parse_host(ws.headers.get("host"))
        origin = ws.headers.get("origin", "")
        cookies = ws.cookies
        grant = grant_from_cookie(cookies, host) if host else None
        # a handshake carries cookies from any page: it must come from this preview origin itself
        same_origin = re.match(r"^https?://([^/]+)$", origin) and re.match(
            r"^https?://([^/]+)$", origin
        ).group(1) == ws.headers.get("host")  # type: ignore[union-attr]
        if grant is None or not same_origin:
            await ws.close(code=CLOSE_REFUSED)
            return
        target = await targets.port_target(grant.org, grant.session, grant.port)
        if target is None or not target.uds:
            await ws.close(code=CLOSE_UNAVAILABLE)
            return
        query = ws.url.query
        uri = f"ws://localhost:{grant.port}/{path}" + (f"?{query}" if query else "")
        requested = [
            p.strip() for p in ws.headers.get("sec-websocket-protocol", "").split(",") if p.strip()
        ]
        try:
            upstream = await websockets.unix_connect(
                target.uds,
                uri,
                subprotocols=requested or None,
                max_size=16 * 1024 * 1024,
                open_timeout=10,
            )
        except (OSError, websockets.WebSocketException, TimeoutError):
            await ws.close(code=CLOSE_UNAVAILABLE)
            return
        await ws.accept(subprotocol=upstream.subprotocol)
        with contextlib.suppress(asyncio.CancelledError):
            await _pump(ws, upstream, idle_s)

    return app


__all__ = ["PortTargets", "create_preview_app"]
