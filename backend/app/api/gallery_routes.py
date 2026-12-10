# ruff: noqa: E501
"""``/api/v1/extensions/gallery/*``: the extension gallery in the VS Code Marketplace wire format (curated tier).

``serviceUrl`` of the server's and the workbench's ``extensionsGallery`` points here. Who may call it is the caller's decision
(``authorize``); the routes never reach the upstream registry for anything outside the curated list."""

from collections.abc import Awaitable, Callable
from typing import Any

from app.services.extensions.gallery import Gallery, GalleryError
from fastapi import FastAPI, HTTPException, Request, Response

PREFIX = "/api/v1/extensions/gallery"
MAX_QUERY_BYTES = 16 * 1024


def register_gallery_routes(
    app: FastAPI, gallery: Gallery, *, authorize: Callable[[Request], Awaitable[None]]
) -> None:
    @app.post(f"{PREFIX}/extensionquery")
    async def extension_query(request: Request) -> dict[str, Any]:
        await authorize(request)
        raw = await request.body()
        if len(raw) > MAX_QUERY_BYTES:
            raise HTTPException(413, "query too large")
        try:
            body = await request.json()
        except ValueError:
            raise HTTPException(400, "not JSON") from None
        if not isinstance(body, dict):
            raise HTTPException(400, "not an object")
        try:
            return await gallery.query(body)
        except (ValueError, TypeError, AttributeError):
            raise HTTPException(400, "unreadable query") from None
        except GalleryError:
            raise HTTPException(502, "the extension registry is unavailable") from None

    @app.get(f"{PREFIX}/control")
    async def control(request: Request) -> dict[str, Any]:
        await authorize(request)
        return {}  # no extension is malicious or deprecated as far as this gallery knows

    @app.get(PREFIX + "/assets/{publisher}/{name}/{version}/{asset_type}")
    async def asset(
        request: Request, publisher: str, name: str, version: str, asset_type: str
    ) -> Response:
        await authorize(request)
        ext_id = f"{publisher}.{name}".lower()
        if not gallery.is_curated(ext_id):
            raise HTTPException(404, "not found")
        try:
            found = await gallery.asset(ext_id, version, asset_type)
        except GalleryError:
            raise HTTPException(
                502, "the package could not be fetched or failed its checks"
            ) from None
        if found is None:
            raise HTTPException(404, "not found")
        data, content_type = found
        return Response(
            data,
            media_type=content_type,
            headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"},
        )
