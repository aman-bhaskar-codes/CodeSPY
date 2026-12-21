"""Web search through a self-hosted SearXNG (``infra/searxng``).

Search results are untrusted: a title or a snippet is whatever a stranger's page says. This module
only asks the configured instance for JSON, keeps the first few results, bounds every field and
drops anything that is not a plain http(s) address. It makes no request to anywhere but the
instance it was given.
"""

from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

MAX_RESULTS = 8
MAX_FIELD = 300
TIMEOUT_SECONDS = 8.0
MAX_QUERY = 300


class SearchUnavailable(Exception):  # noqa: N818 -- a fact about the service, not a fault
    pass


@dataclass(frozen=True)
class SearchResult:
    title: str
    url: str
    snippet: str


def _clean(value: object, limit: int = MAX_FIELD) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit]


def _plain_url(value: object) -> str | None:
    text = str(value or "")
    if len(text) > 2048:
        return None
    parts = urlsplit(text)
    if (
        parts.scheme not in {"http", "https"}
        or not parts.hostname
        or parts.username
        or parts.password
    ):
        return None
    return text


class SearxSearch:
    def __init__(self, base_url: str, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        parts = urlsplit(base_url)
        if (
            parts.scheme not in {"http", "https"}
            or not parts.hostname
            or parts.path not in {"", "/"}
        ):
            raise ValueError("the search address must be an http(s) origin")
        self._base = f"{parts.scheme}://{parts.netloc}"
        self._transport = transport

    async def search(self, query: str) -> list[SearchResult]:
        query = " ".join(query.split())[:MAX_QUERY]
        if not query:
            return []
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=TIMEOUT_SECONDS, follow_redirects=False
            ) as client:
                response = await client.get(
                    self._base + "/search",
                    params={"q": query, "format": "json", "safesearch": "1"},
                )
        except httpx.HTTPError as error:
            raise SearchUnavailable("the search service did not answer") from error
        if response.status_code != 200:
            raise SearchUnavailable(f"the search service answered {response.status_code}")
        try:
            items = response.json().get("results", [])
        except ValueError as error:
            raise SearchUnavailable("the search service answered with something else") from error
        results: list[SearchResult] = []
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict) or (url := _plain_url(item.get("url"))) is None:
                continue
            results.append(
                SearchResult(_clean(item.get("title")), url, _clean(item.get("content")))
            )
            if len(results) == MAX_RESULTS:
                break
        return results
