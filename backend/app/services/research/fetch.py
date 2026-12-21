"""Fetch one public web page for the agent, safely.

The page is untrusted data. This module only decides whether a request may leave the machine and
turns the answer into bounded plain text with a digest and a time, so the agent can cite it.

* Only ``http`` and ``https`` on the default ports, no credentials in the address.
* The host is resolved here and every address must be public: loopback, private, link-local
  (including the cloud metadata address), carrier-grade NAT, multicast and reserved ranges are
  refused. The connection goes to the address checked, so a name that answers differently a moment
  later changes nothing. A redirect is a new request and is checked the same way (at most three).
* At most 200 KB are read, in 8 seconds, from ``text``, ``json`` or ``xml`` answers.
"""

import asyncio
import hashlib
import ipaddress
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import httpx

MAX_BYTES = 200 * 1024
MAX_TEXT = 60_000
MAX_REDIRECTS = 3
TOTAL_SECONDS = 8.0
ALLOWED_TYPES = ("text/", "application/json", "application/xml", "application/xhtml+xml")

Resolver = Callable[[str], Awaitable[list[str]]]


class FetchRefused(Exception):  # noqa: N818 -- a refusal, not a fault
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class FetchedPage:
    url: str
    final_url: str
    status: int
    content_type: str
    text: str
    sha256: str
    fetched_at: str
    truncated: bool


def is_public(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


async def system_resolver(host: str) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return sorted({str(info[4][0]) for info in infos})


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "template", "noscript", "svg"}:
            self.hidden += 1
        elif tag in {"p", "br", "li", "h1", "h2", "h3", "h4", "tr", "pre", "div"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "template", "noscript", "svg"}:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def readable(body: str, content_type: str) -> str:
    if "html" in content_type:
        parser = _Text()
        parser.feed(body)
        body = "".join(parser.parts)
    lines = [" ".join(line.split()) for line in body.splitlines()]
    return "\n".join(line for line in lines if line)


def _check(url: str) -> tuple[str, str, int]:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise FetchRefused("scheme_refused")
    if parts.username or parts.password:
        raise FetchRefused("credentials_refused")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        raise FetchRefused("port_refused") from None
    if port not in {80, 443}:
        raise FetchRefused("port_refused")
    return parts.scheme, parts.hostname, port


async def fetch_page(
    url: str,
    *,
    resolver: Resolver = system_resolver,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FetchedPage:
    if len(url) > 2048:
        raise FetchRefused("url_too_long")
    current = url
    async with asyncio.timeout(TOTAL_SECONDS):
        for _ in range(MAX_REDIRECTS + 1):
            scheme, host, port = _check(current)
            if host.replace(".", "").isdigit() or ":" in host:
                addresses = [host.strip("[]")]  # a literal address is checked the same way
            else:
                addresses = await resolver(host)
            if not addresses or not all(is_public(a) for a in addresses):
                raise FetchRefused("address_refused")
            ip = addresses[0]
            target = f"{scheme}://{ip if ':' not in ip else f'[{ip}]'}:{port}{_path(current)}"
            async with (
                httpx.AsyncClient(
                    transport=transport or httpx.AsyncHTTPTransport(),
                    trust_env=False,
                    follow_redirects=False,
                    timeout=httpx.Timeout(TOTAL_SECONDS),
                ) as client,
                client.stream(
                    "GET",
                    target,
                    headers={
                        "Host": host,
                        "Accept": "text/html,text/plain,application/json;q=0.8",
                        "Accept-Encoding": "identity",
                        "User-Agent": "CodeSPY-research/1",
                    },
                    extensions={"sni_hostname": host},
                ) as response,
            ):
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location", "")
                    if not location:
                        raise FetchRefused("redirect_invalid")
                    current = urljoin(current, location)
                    continue
                content_type = (
                    response.headers.get("content-type", "").split(";")[0].strip().lower()
                )
                if not content_type.startswith(ALLOWED_TYPES):
                    raise FetchRefused("content_type_refused")
                raw = bytearray()
                truncated = False
                async for block in response.aiter_bytes():
                    raw.extend(block)
                    if len(raw) > MAX_BYTES:
                        del raw[MAX_BYTES:]
                        truncated = True
                        break
                text = readable(bytes(raw).decode("utf-8", "replace"), content_type)
                if len(text) > MAX_TEXT:
                    text, truncated = text[:MAX_TEXT], True
                return FetchedPage(
                    url=url,
                    final_url=current,
                    status=response.status_code,
                    content_type=content_type,
                    text=text,
                    sha256=hashlib.sha256(bytes(raw)).hexdigest(),
                    fetched_at=datetime.now(UTC).isoformat(timespec="seconds"),
                    truncated=truncated,
                )
    raise FetchRefused("too_many_redirects")


def _path(url: str) -> str:
    parts = urlsplit(url)
    return (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
