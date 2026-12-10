# ruff: noqa: S104
# ruff: noqa: E501
"""The egress proxy's rules, with real sockets and no network: what it allows, what it refuses, and what it logs."""

import asyncio
import json

import pytest
from app.adapters.sandbox.egress_proxy import REGISTRIES, EgressProxy, address_allowed, host_allowed


def test_host_rules_exact_wildcard_and_never_an_address():
    allow = ["pypi.org", "*.pythonhosted.org"]
    assert host_allowed("pypi.org", allow) and host_allowed("PyPI.org.", allow)
    assert host_allowed("files.pythonhosted.org", allow) and host_allowed(
        "a.b.pythonhosted.org", allow
    )
    assert not host_allowed("pythonhosted.org", allow)  # *.x does not include x itself
    assert not host_allowed("evilpypi.org", allow) and not host_allowed("pypi.org.evil.test", allow)
    assert not host_allowed("example.com", allow) and not host_allowed("", allow)
    for literal in ("1.2.3.4", "10.0.0.1", "127.0.0.1", "[::1]", "169.254.169.254"):
        assert not host_allowed(
            literal, ["1.2.3.4", "10.0.0.1", "*", "127.0.0.1", "169.254.169.254"]
        )  # even if listed
    assert (
        "pypi.org" in REGISTRIES
        and "registry.npmjs.org" in REGISTRIES
        and "github.com" in REGISTRIES
    )
    # Git over HTTPS (clone, fetch, push) and the GitHub API need all four of these, and no wildcard
    for git_host in (
        "github.com",
        "api.github.com",
        "codeload.github.com",
        "objects.githubusercontent.com",
    ):
        assert host_allowed(git_host, REGISTRIES), git_host
    assert not host_allowed("gist.github.com", REGISTRIES) and not host_allowed(
        "evil-github.com", REGISTRIES
    )


@pytest.mark.parametrize(
    "address",
    [
        "10.0.0.1",
        "127.0.0.1",
        "169.254.169.254",
        "100.64.0.1",
        "172.16.5.4",
        "192.168.1.1",
        "0.0.0.0",
        "224.0.0.1",
        "::1",
        "fe80::1",
        "fc00::1",
        "::ffff:10.0.0.1",
        "::ffff:169.254.169.254",
        "255.255.255.255",
        "not-an-ip",
    ],
)
def test_non_public_addresses_are_refused(address):
    assert not address_allowed(address)


@pytest.mark.parametrize("address", ["8.8.8.8", "151.101.1.63", "2606:4700:4700::1111"])
def test_public_addresses_are_allowed(address):
    assert address_allowed(address)


class Upstream:
    """A tiny TCP server that answers whatever it is sent with ``echo:<data>``."""

    async def __aenter__(self):
        async def handle(reader, writer):
            data = await reader.read(100)
            writer.write(b"echo:" + data)
            await writer.drain()
            writer.close()

        self.server = await asyncio.start_server(handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *exc):
        self.server.close()
        await self.server.wait_closed()


async def ask(proxy_port: int, request: bytes, then: bytes = b"") -> bytes:
    reader, writer = await asyncio.open_connection("127.0.0.1", proxy_port)
    writer.write(request)
    await writer.drain()
    out = b""
    head = await reader.readuntil(b"\r\n\r\n") if request.startswith(b"CONNECT") else b""
    out += head
    if then and b" 200 " in head:
        writer.write(then)
        await writer.drain()
    try:
        out += await asyncio.wait_for(reader.read(), timeout=5)
    finally:
        writer.close()
    return out


async def running(
    rows, resolver, *, ports=(443,), address_ok=None, allow=("pypi.org", "*.pythonhosted.org")
):
    proxy = EgressProxy(
        allow, session="s1", ports=ports, resolver=resolver, log=rows.append, address_ok=address_ok
    )
    server = await proxy.serve("127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


async def test_an_allowed_name_with_public_addresses_is_tunnelled_and_logged_without_content():
    rows: list[dict] = []
    async with Upstream() as up:

        async def resolver(host, port):
            return ["127.0.0.1"]  # the test's stand-in for a public address

        server, port = await running(rows, resolver, ports=(up.port,), address_ok=lambda a: True)
        try:
            reply = await ask(
                port,
                f"CONNECT pypi.org:{up.port} HTTP/1.1\r\nHost: pypi.org\r\nProxy-Authorization: Basic c2VjcmV0\r\n\r\n".encode(),
                b"GET /secret-path HTTP/1.1\r\n",
            )
        finally:
            server.close()
            await server.wait_closed()
    assert b"200 Connection established" in reply and b"echo:GET /secret-path" in reply
    await asyncio.sleep(0.1)
    [row] = [r for r in rows if r["verdict"] == "allowed"]
    assert (
        row["host"] == "pypi.org"
        and row["session"] == "s1"
        and row["bytes_up"] > 0
        and row["bytes_down"] > 0
    )
    text = json.dumps(rows)
    assert "secret-path" not in text and "c2VjcmV0" not in text  # no path, no headers, no content


async def test_everything_else_is_refused_with_a_reason_and_a_log_line():
    rows: list[dict] = []

    async def resolver(host, port):
        return {
            "rebind.pypi.org": ["8.8.8.8", "10.0.0.5"],
            "private.pypi.org": ["192.168.0.9"],
            "metadata.pypi.org": ["169.254.169.254"],
            "empty.pypi.org": [],
        }.get(host, ["8.8.8.8"])

    async def broken(host, port):
        raise OSError("no such host")

    server, port = await running(rows, resolver, allow=("pypi.org", "*.pypi.org"))
    try:
        cases = {
            "GET http://pypi.org/ HTTP/1.1\r\n\r\n": b"405",  # not a tunnel
            "CONNECT pypi.org:80 HTTP/1.1\r\n\r\n": b"403",  # a port that is not allowed
            "CONNECT example.com:443 HTTP/1.1\r\n\r\n": b"403",  # a name that is not listed
            "CONNECT 8.8.8.8:443 HTTP/1.1\r\n\r\n": b"403",  # an address literal
            "CONNECT localhost:443 HTTP/1.1\r\n\r\n": b"403",
            "CONNECT 169.254.169.254:443 HTTP/1.1\r\n\r\n": b"403",
            "CONNECT private.pypi.org:443 HTTP/1.1\r\n\r\n": b"403",  # a listed name that resolves to a private address
            "CONNECT metadata.pypi.org:443 HTTP/1.1\r\n\r\n": b"403",  # ... to the cloud metadata address
            "CONNECT rebind.pypi.org:443 HTTP/1.1\r\n\r\n": b"403",  # one public and one private answer: refused as a whole
            "CONNECT empty.pypi.org:443 HTTP/1.1\r\n\r\n": b"403",  # no answer at all
            "garbage\r\n\r\n": b"400",
        }
        for request, status in cases.items():
            reply = await ask(port, request.encode())
            assert status in reply.split(b"\r\n", 1)[0], (request, reply)
    finally:
        server.close()
        await server.wait_closed()
    assert {r["verdict"] for r in rows} >= {"port_refused", "host_refused", "address_refused"}
    assert not [r for r in rows if r["verdict"] == "allowed"]

    server, port = await running(rows, broken)
    try:
        assert (
            b"502"
            in (await ask(port, b"CONNECT pypi.org:443 HTTP/1.1\r\n\r\n")).split(b"\r\n", 1)[0]
        )
    finally:
        server.close()
        await server.wait_closed()
    assert rows[-1]["verdict"] == "dns_failed"


async def test_the_connection_goes_to_the_address_that_was_checked_not_to_a_second_lookup():
    answers = iter(
        [["127.0.0.1"], ["10.0.0.1"]]
    )  # a name that changes its answer between lookups (DNS rebinding)
    asked: list[str] = []

    async def resolver(host, port):
        asked.append(host)
        return next(answers)

    rows: list[dict] = []
    async with Upstream() as up:
        server, port = await running(
            rows, resolver, ports=(up.port,), address_ok=lambda a: a == "127.0.0.1"
        )
        try:
            reply = await ask(
                port, f"CONNECT pypi.org:{up.port} HTTP/1.1\r\n\r\n".encode(), b"hello"
            )
        finally:
            server.close()
            await server.wait_closed()
    assert b"echo:hello" in reply and asked == [
        "pypi.org"
    ]  # looked up once; the tunnel used that answer
