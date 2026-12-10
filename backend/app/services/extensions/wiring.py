# ruff: noqa: E501
"""Builds the gallery from the environment. Off unless ``CODESPY_GALLERY_ENABLED=1``, because it makes outbound requests to the
extension registry. ``CODESPY_GALLERY_DIR`` is where packages are kept; ``CODESPY_GALLERY_KEY`` (24+ characters) turns on the
address the dev container's server uses; ``CODESPY_GALLERY_FALLBACK_BASE`` is that address as the container reaches it."""

import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fastapi import FastAPI

from app.adapters.extensions_openvsx import OpenVsxUpstream
from app.services.extensions.gallery import DirectoryVsixStore, Gallery, default_curated


def gallery_from_environment() -> tuple[Gallery, str | None] | None:
    if os.environ.get("CODESPY_GALLERY_ENABLED") != "1":
        return None
    root = Path(
        os.environ.get("CODESPY_GALLERY_DIR") or Path(tempfile.gettempdir()) / "codespy-gallery"
    )
    gallery = Gallery(
        default_curated(),
        OpenVsxUpstream(),
        DirectoryVsixStore(root),
        fallback_base=os.environ.get("CODESPY_GALLERY_FALLBACK_BASE") or None,
    )
    return gallery, os.environ.get("CODESPY_GALLERY_KEY") or None


def keyed_gallery_app(gallery: Gallery, key: str) -> "FastAPI":
    """A small app that serves only the keyed gallery address, for the dev container's server to reach on its own port: the main
    app only answers its own host name and sits behind the sign-in, and the server can do neither."""
    from fastapi import FastAPI, HTTPException, Request

    from app.api.gallery_routes import register_gallery_routes

    async def deny(request: Request) -> None:
        raise HTTPException(401, "sign in")  # the browser address is not served here

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    register_gallery_routes(app, gallery, authorize=deny, key=key)
    return app
