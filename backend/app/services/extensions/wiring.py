# ruff: noqa: E501
"""Builds the gallery from the environment. Off unless ``CODESPY_GALLERY_ENABLED=1``, because it makes outbound requests to the
extension registry. ``CODESPY_GALLERY_DIR`` is where packages are kept; ``CODESPY_GALLERY_KEY`` (24+ characters) turns on the
address the dev container's server uses."""

import os
import tempfile
from pathlib import Path

from app.adapters.extensions_openvsx import OpenVsxUpstream
from app.services.extensions.gallery import DirectoryVsixStore, Gallery, default_curated


def gallery_from_environment() -> tuple[Gallery, str | None] | None:
    if os.environ.get("CODESPY_GALLERY_ENABLED") != "1":
        return None
    root = Path(
        os.environ.get("CODESPY_GALLERY_DIR") or Path(tempfile.gettempdir()) / "codespy-gallery"
    )
    gallery = Gallery(default_curated(), OpenVsxUpstream(), DirectoryVsixStore(root))
    return gallery, os.environ.get("CODESPY_GALLERY_KEY") or None
