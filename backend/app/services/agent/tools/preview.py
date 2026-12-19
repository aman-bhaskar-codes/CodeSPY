"""Inspect a session preview's initial HTML without giving the browser network access."""

import hashlib
import re
from collections.abc import Awaitable, Callable
from html.parser import HTMLParser
from typing import Protocol
from uuid import UUID

import httpx

from app.contracts.agent_tools import AgentToolArgs, AgentToolResultV1
from app.domain.scope import TenantContext
from app.ports.remote import RemoteTarget
from app.services.agent.tools.base import Tool, ToolContext, fail, succeed

MAX_HTML = 64 * 1024
MAX_DOM = 128 * 1024
PortTarget = Callable[[UUID, UUID, int], Awaitable[RemoteTarget | None]]


class PreviewRenderer(Protocol):
    async def render(self, html: bytes) -> bytes: ...


class PreviewUnavailableError(Exception):
    """The isolated renderer could not produce a bounded DOM."""


def requested_preview_port(text: str) -> int | None:
    """Only an explicit port from the user's turn can become a preview destination."""
    pattern = r"\bport\s+([0-9]{1,5})\b"
    alternatives = pattern + r"\s*(?:,|/|\bor\b|\band\b)\s*[0-9]"
    ports = set(re.findall(pattern, text, re.IGNORECASE))
    if len(ports) != 1 or re.search(alternatives, text, re.IGNORECASE):
        return None
    port = int(ports.pop())
    return port if 1024 <= port <= 65535 else None


class DomText(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "template"}:
            self.hidden += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "template"}:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data: str) -> None:
        if not self.hidden and (text := data.strip()):
            self.parts.append(text)


async def fetch_preview(
    target_lookup: PortTarget, identity: TenantContext, session_id: UUID, port: int
) -> bytes | AgentToolResultV1:
    # The browser never receives the port bridge, session authority or upstream headers.
    target = await target_lookup(identity.org_id, session_id, port)
    if target is None or not target.uds:
        return fail("unavailable", "preview_unavailable", "The session preview is unavailable.")
    async with (
        httpx.AsyncClient(
            transport=httpx.AsyncHTTPTransport(uds=target.uds),
            timeout=httpx.Timeout(4.0),
            trust_env=False,
            follow_redirects=False,
        ) as client,
        client.stream(
            "GET",
            "http://preview/",
            headers={
                "Host": f"localhost:{port}",
                "Accept": "text/html",
                "Accept-Encoding": "identity",
            },
        ) as response,
    ):
        if 300 <= response.status_code < 400:
            return fail("denied", "preview_redirect", "The preview root returned a redirect.")
        if (
            response.status_code != 200
            or response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            != "text/html"
            or response.headers.get("content-encoding", "identity").lower() != "identity"
        ):
            return fail("unavailable", "preview_not_html", "The preview did not return HTML.")
        body = bytearray()
        async for chunk in response.aiter_raw(chunk_size=8192):
            if len(body) + len(chunk) > MAX_HTML:
                return fail("invalid", "preview_too_large", "The preview HTML is too large.")
            body.extend(chunk)
    return bytes(body)


class PreviewArgs(AgentToolArgs):
    pass


class InspectPreview(Tool):
    name = "inspect_session_preview"
    source = "workspace_preview"
    description = "Read initial HTML for the preview port named by the user."
    args_model = PreviewArgs
    timeout_seconds = 20
    max_argument_bytes = 64

    def __init__(
        self,
        target: PortTarget,
        renderer: PreviewRenderer,
        identity: TenantContext,
        session_id: UUID,
        port: int,
    ) -> None:
        self.target = target
        self.renderer = renderer
        self.identity = identity
        self.session_id = session_id
        self.port = port

    async def run(self, ctx: ToolContext, args: PreviewArgs) -> AgentToolResultV1:
        try:
            body = await fetch_preview(self.target, self.identity, self.session_id, self.port)
            if isinstance(body, AgentToolResultV1):
                return body
            dom = await self.renderer.render(bytes(body))
            if len(dom) > MAX_DOM:
                raise PreviewUnavailableError
            parsed = DomText()
            parsed.feed(dom.decode("utf-8"))
            parsed.close()
        except (httpx.HTTPError, PreviewUnavailableError, UnicodeError, AssertionError):
            return fail("unavailable", "preview_unavailable", "The preview could not be inspected.")
        return succeed(
            "\n".join(parsed.parts),
            summary=f"Inspected initial HTML on preview port {self.port}.",
            data={"port": self.port, "html_sha256": hashlib.sha256(body).hexdigest()},
        )
