"""The files a previewed page links to, collected from the preview itself under hard bounds.

The isolated browser has no network. To render a page as a person sees it, the backend asks the
session's own preview for each local file the page references (stylesheets, scripts, images, fonts
and the images or fonts a stylesheet names) and hands the browser that exact set. The browser serves
only those paths, so nothing outside the manifest is reachable and a referenced file that could not
be fetched is reported, never silently dropped.
"""

import posixpath
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit
from uuid import UUID

import httpx

from app.domain.scope import TenantContext
from app.services.agent.tools.preview import PortTarget

MAX_ASSETS = 100
MAX_ASSET_BYTES = 3 * 1024 * 1024
MAX_TOTAL_BYTES = 12 * 1024 * 1024
MAX_PATH = 512

ALLOWED_TYPES = frozenset(
    {
        "text/css",
        "text/javascript",
        "application/javascript",
        "image/png",
        "image/jpeg",
        "image/gif",
        "image/webp",
        "image/svg+xml",
        "image/x-icon",
        "image/vnd.microsoft.icon",
        "font/woff",
        "font/woff2",
    }
)

#: (status, content type, body) for one path, or None when the preview could not answer.
Fetch = Callable[[str], Awaitable[tuple[int, str, bytes] | None]]


@dataclass(frozen=True)
class Resource:
    path: str
    content_type: str
    data: bytes


def local_path(reference: str, base: str = "/") -> str | None:
    """A normalised absolute path for a same-origin reference, or None if it must not be fetched."""
    reference = reference.strip()
    if not reference or len(reference) > MAX_PATH or "\\" in reference:
        return None
    if any(ord(char) < 32 for char in reference):
        return None
    parts = urlsplit(reference)
    if parts.scheme or parts.netloc or reference.startswith("//") or not parts.path:
        return None
    path = unquote(parts.path)
    if not path.startswith("/"):
        path = posixpath.dirname(base).rstrip("/") + "/" + path
    stack: list[str] = []
    for segment in path.split("/"):
        if segment in {"", "."}:
            continue
        if segment == "..":
            if not stack:
                return None  # climbs out of the preview root
            stack.pop()
        else:
            stack.append(segment)
    if not stack or stack[0] == "api":
        return None
    return "/" + "/".join(stack)


class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.found: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value for name, value in attrs if value is not None}
        if tag == "link" and {"stylesheet", "icon"} & set(values.get("rel", "").lower().split()):
            self.found.append(values.get("href", ""))
        elif tag in {"script", "img", "source"} and "src" in values:
            self.found.append(values["src"])
        elif tag == "video" and "poster" in values:
            self.found.append(values["poster"])


def html_references(html: bytes) -> list[str]:
    parser = _Links()
    parser.feed(html.decode("utf-8", errors="replace"))
    return parser.found


_CSS_URL = re.compile(r"url\(\s*(['\"]?)([^'\")]+)\1\s*\)", re.IGNORECASE)
_CSS_IMPORT = re.compile(r"@import\s+(?:url\(\s*)?['\"]([^'\"]+)['\"]", re.IGNORECASE)


def css_references(css: bytes) -> list[str]:
    text = css.decode("utf-8", errors="replace")
    return [match.group(2) for match in _CSS_URL.finditer(text)] + _CSS_IMPORT.findall(text)


async def gather_resources(html: bytes, fetch: Fetch) -> tuple[list[Resource], list[str]]:
    """Fetch every local file the page and its stylesheets reference: (files, misses)."""
    queue = [path for ref in html_references(html) if (path := local_path(ref))]
    seen: set[str] = set()
    resources: list[Resource] = []
    missing: list[str] = []
    total = 0
    while queue:
        path = queue.pop(0)
        if path in seen:
            continue
        seen.add(path)
        if len(resources) >= MAX_ASSETS:
            missing.append(path)
            continue
        reply = await fetch(path)
        if reply is None:
            missing.append(path)
            continue
        status, content_type, body = reply
        content_type = content_type.split(";", 1)[0].strip().lower()
        if (
            status != 200
            or content_type not in ALLOWED_TYPES
            or len(body) > MAX_ASSET_BYTES
            or total + len(body) > MAX_TOTAL_BYTES
        ):
            missing.append(path)
            continue
        total += len(body)
        resources.append(Resource(path, content_type, body))
        if content_type == "text/css":
            queue.extend(p for ref in css_references(body) if (p := local_path(ref, path)))
    return resources, missing


async def fetch_resources(
    target_lookup: PortTarget, identity: TenantContext, session_id: UUID, port: int, html: bytes
) -> tuple[list[Resource], list[str]]:
    """The page's local files, read from the session's own preview and nowhere else."""
    target = await target_lookup(identity.org_id, session_id, port)
    if target is None or not target.uds:
        references = [path for ref in html_references(html) if (path := local_path(ref))]
        return [], list(dict.fromkeys(references))[:MAX_ASSETS]
    async with httpx.AsyncClient(
        transport=httpx.AsyncHTTPTransport(uds=target.uds),
        timeout=httpx.Timeout(4.0),
        trust_env=False,
        follow_redirects=False,
    ) as client:

        async def fetch(path: str) -> tuple[int, str, bytes] | None:
            try:
                async with client.stream(
                    "GET",
                    f"http://preview{path}",
                    headers={"Host": f"localhost:{port}", "Accept-Encoding": "identity"},
                ) as response:
                    body = bytearray()
                    async for chunk in response.aiter_raw(chunk_size=8192):
                        body.extend(chunk)
                        if len(body) > MAX_ASSET_BYTES:
                            return 413, "", b""  # too large: a miss, without holding it
                    return (
                        response.status_code,
                        response.headers.get("content-type", ""),
                        bytes(body),
                    )
            except httpx.HTTPError:
                return None

        return await gather_resources(html, fetch)
