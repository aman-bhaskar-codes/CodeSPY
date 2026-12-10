# ruff: noqa: E501
"""Open VSX as the upstream of the extension gallery. Only ``open-vsx.org`` is ever contacted, and only over HTTPS: the download
address the registry names is checked against that host before it is fetched, so a hostile registry answer cannot point the proxy elsewhere."""

from urllib.parse import urlsplit

import httpx
from app.services.extensions.gallery import MAX_VSIX_BYTES, GalleryError, UpstreamVersion

HOST = "open-vsx.org"
TIMEOUT = httpx.Timeout(20.0, connect=5.0)


class OpenVsxUpstream:
    def __init__(
        self, client: httpx.AsyncClient | None = None, *, base: str = f"https://{HOST}"
    ) -> None:
        self._client = client or httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False)
        self._base = base.rstrip("/")

    def _allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        return parts.scheme == "https" and parts.hostname == urlsplit(self._base).hostname

    async def _metadata(self, ext_id: str, version: str | None) -> dict[str, object] | None:
        publisher, name = ext_id.split(".", 1)
        path = f"{self._base}/api/{publisher}/{name}" + (f"/{version}" if version else "")
        response = await self._client.get(path)
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise GalleryError(f"the registry answered {response.status_code}")
        data = response.json()
        return data if isinstance(data, dict) else None

    async def latest(self, ext_id: str) -> UpstreamVersion | None:
        data = await self._metadata(ext_id, None)
        if data is None or not isinstance(data.get("version"), str):
            return None
        return UpstreamVersion(
            version=str(data["version"]),
            display_name=str(data.get("displayName") or ""),
            description=str(data.get("description") or ""),
            verified_publisher=bool(data.get("verified")),
        )

    async def fetch(self, ext_id: str, version: str) -> bytes:
        data = await self._metadata(ext_id, version)
        files = data.get("files") if data else None
        url = files.get("download") if isinstance(files, dict) else None
        if not isinstance(url, str) or not self._allowed(url):
            raise GalleryError("the registry gave no download address on its own host")
        chunks: list[bytes] = []
        size = 0
        async with self._client.stream("GET", url) as response:
            if response.status_code != 200:
                raise GalleryError(f"the download answered {response.status_code}")
            async for chunk in response.aiter_bytes():
                size += len(chunk)
                if size > MAX_VSIX_BYTES:
                    raise GalleryError("the package is larger than the limit")
                chunks.append(chunk)
        return b"".join(chunks)
