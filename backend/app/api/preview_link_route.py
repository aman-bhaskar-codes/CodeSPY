# ruff: noqa: E501
"""``POST /api/v1/agent-sessions/{id}/ports/{port}/preview-link``: a one-time link that opens a port of the session's dev server on the preview origin."""

from collections.abc import Awaitable, Callable
from urllib.parse import quote, unquote
from uuid import UUID

from app.domain.errors import PersistenceError
from app.domain.scope import TenantContext
from app.models.agent_tables import agent_sessions
from app.security.capabilities import Capability, require
from app.services.preview import CODE_SECONDS, PreviewLinks
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

MIN_PORT = 1024


def register_preview_link_route(
    app: FastAPI,
    links: PreviewLinks | None,
    *,
    resource_context: Callable[..., Awaitable[TenantContext]],
) -> None:
    @app.post("/api/v1/agent-sessions/{session_id}/ports/{port}/preview-link")
    async def preview_link(request: Request, session_id: UUID, port: int) -> JSONResponse:
        try:
            # write=True: the session's owner only, as for the terminal
            ctx = await resource_context(request, agent_sessions, session_id, write=True)
            require(ctx, Capability.AGENT_TERMINAL)
        except (HTTPException, PersistenceError):
            raise HTTPException(404, "resource unavailable") from None
        if links is None:
            raise HTTPException(404, "resource unavailable")
        if not MIN_PORT <= port <= 65535:
            raise HTTPException(422, "port must be between 1024 and 65535")
        url = links.link(ctx.org_id, session_id, port, ctx.principal_id)
        return JSONResponse(
            {"url": url, "expires_in": CODE_SECONDS}, headers={"Cache-Control": "no-store"}
        )

    async def open_port(
        request: Request, session_id: UUID, port: int, rest: str
    ) -> RedirectResponse:
        """What the workbench's Ports view links to: a stable address that, when the person follows it, makes the one-time link and
        sends the browser there. Only a navigation from this site (or typed in) counts: another site cannot make a visitor open a port.
        The page to land on is the rest of the path and the query (the editor may write ``=`` in a query as ``%3D``, so it is decoded)."""
        if request.headers.get("sec-fetch-site") not in ("same-origin", "none"):
            raise HTTPException(403, "open this from the workbench")
        try:
            ctx = await resource_context(request, agent_sessions, session_id, write=True)
            require(ctx, Capability.AGENT_TERMINAL)
        except (HTTPException, PersistenceError):
            raise HTTPException(404, "resource unavailable") from None
        if links is None:
            raise HTTPException(404, "resource unavailable")
        if not MIN_PORT <= port <= 65535:
            raise HTTPException(422, "port must be between 1024 and 65535")
        url = links.link(ctx.org_id, session_id, port, ctx.principal_id)
        landing = "/" + rest.lstrip("/")
        if request.url.query:
            landing += "?" + unquote(request.url.query)
        if landing.startswith("//") or "\\" in landing:
            landing = "/"
        return RedirectResponse(
            f"{url}&next={quote(landing, safe='/?&=%#:@+,;~')}",
            status_code=303,
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )

    @app.get("/api/v1/agent-sessions/{session_id}/ports/{port}/open")
    async def open_port_root(request: Request, session_id: UUID, port: int) -> RedirectResponse:
        return await open_port(request, session_id, port, "")

    @app.get("/api/v1/agent-sessions/{session_id}/ports/{port}/open/{rest:path}")
    async def open_port_path(
        request: Request, session_id: UUID, port: int, rest: str
    ) -> RedirectResponse:
        return await open_port(request, session_id, port, rest)
