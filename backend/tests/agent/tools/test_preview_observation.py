import asyncio
from contextlib import asynccontextmanager
from uuid import uuid4

import pytest
from app.domain.scope import OrgRole, TenantContext
from app.ports.remote import RemoteTarget
from app.services.agent.tools.preview import (
    MAX_HTML,
    InspectPreview,
    PreviewArgs,
    requested_preview_port,
)


@asynccontextmanager
async def serve(path, body, status=b"200 OK", headers=b""):
    requests = []

    async def reply(reader, writer):
        try:
            requests.append(await reader.readuntil(b"\r\n\r\n"))
            writer.write(
                b"HTTP/1.1 "
                + status
                + b"\r\nConnection: close\r\nContent-Type: text/html\r\n"
                + headers
                + b"\r\n"
                + body
            )
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    async with await asyncio.start_unix_server(reply, path=path):
        yield requests


@pytest.mark.parametrize(
    ("text", "port"),
    [
        ("Check preview on port 3000", 3000),
        ("Check preview on PORT 65535", 65535),
        ("Check preview on port 3000 or port 3001", None),
        ("Check preview on port 3000 or 3001", None),
        ("Check preview on port 1023", None),
        ("Check preview on port 65536", None),
        ("Check preview at http://localhost:3000", None),
    ],
)
def test_only_explicit_user_port(text, port):
    assert requested_preview_port(text) == port


@pytest.mark.parametrize(
    ("status", "headers", "body", "error"),
    [
        (b"200 OK", b"", b"<h1>Expected heading</h1><script>hidden script</script>", None),
        (b"302 Found", b"Location: https://example.invalid/\r\n", b"", "preview_redirect"),
        (b"302 Found", b"Location: /next\r\n", b"", "preview_redirect"),
        (b"200 OK", b"Content-Encoding: gzip\r\n", b"data", "preview_not_html"),
        (b"200 OK", b"", b"x" * (MAX_HTML + 1), "preview_too_large"),
    ],
)
async def test_preview_observation_only_reads_one_scoped_html(status, headers, body, error):
    # Unix socket paths must fit sockaddr_un, even under deeply nested pytest directories.
    import tempfile
    from pathlib import Path

    scope = TenantContext(org_id=uuid4(), principal_id=uuid4(), role=OrgRole.MEMBER)
    session_id = uuid4()
    calls = []

    class Renderer:
        async def render(self, html):
            calls.append(html)
            return html

    with tempfile.TemporaryDirectory(dir="/tmp") as socket_dir:
        socket = Path(socket_dir) / "p.sock"

        async def target(org, session, port):
            assert (org, session, port) == (scope.org_id, session_id, 3000)
            return RemoteTarget(uds=str(socket))

        async with serve(socket, body, status, headers) as requests:
            tool = InspectPreview(target, Renderer(), scope, session_id, 3000)
            result = await tool.run(None, PreviewArgs())
        assert len(requests) == 1
        assert requests[0].startswith(b"GET / HTTP/1.1\r\n")
        assert b"host: localhost:3000\r\n" in requests[0].lower()
        assert b"cookie:" not in requests[0].lower()
        assert b"authorization:" not in requests[0].lower()

    assert result.error_code == error
    if error is None:
        assert calls == [body]
        assert result.content == "Expected heading"
        assert result.data["port"] == 3000
        assert len(result.data["html_sha256"]) == 64
    else:
        assert calls == []


async def test_docker_browser_receives_no_host_network_or_mounts(monkeypatch):
    from app.adapters.sandbox.preview_browser import DockerPreviewRenderer

    stdin = []
    dom = b"<html><body>Preview</body></html>"

    class Input:
        def write(self, data):
            stdin.append(data)

        async def drain(self):
            pass

        def close(self):
            pass

    class Process:
        returncode = None

        def __init__(self):
            self.stdin = Input()
            self.stdout = asyncio.StreamReader()
            self.stdout.feed_data(dom)
            self.stdout.feed_eof()

        async def wait(self):
            self.returncode = 0
            return 0

    async def start(*args, **kwargs):
        assert args[:2] == ("docker", "run")
        assert "--pull=never" in args
        assert "--network=none" in args
        assert "--read-only" in args
        assert "--cap-drop=ALL" in args
        assert "--user=65532:65532" in args
        assert "--mount" not in args and "-v" not in args
        assert "page-canary" not in " ".join(args)
        return Process()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", start)
    result = await DockerPreviewRenderer("codespy-preview:fixture").render(b"<h1>page-canary</h1>")
    assert result == dom
    assert b"default-src 'none'" in stdin[0]
    assert stdin[0].endswith(b"<h1>page-canary</h1>")
