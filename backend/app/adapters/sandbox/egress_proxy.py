# ruff: noqa: E501
"""The egress proxy for dev containers (DE-5): an HTTP CONNECT proxy that lets a session's container reach package registries and nothing else.

It runs as its own container, attached to the session's private network (where the dev container is) and to an outside network, so the dev container has
no route of its own. It is a plain TCP tunnel: no TLS interception, no certificate of ours. A request is allowed only when

* it is ``CONNECT host:port`` with the port in the allowed set (443 by default),
* ``host`` is a name on the allowlist (an exact name or a ``*.suffix`` entry), never an address literal, and
* every address the name resolves to (looked up here, by the proxy) is a public one: loopback, private, link-local (including the cloud metadata
  address 169.254.169.254), carrier-grade NAT, multicast and reserved ranges are refused. The connection is made to the address that was checked, so a
  name that answers differently a moment later (DNS rebinding) changes nothing.

Each tunnel is logged as one JSON line: time, session, host, bytes each way, seconds, verdict. Never the path, headers or content.
This file is standard-library only: it is also mounted into the proxy container and run there with ``python3 egress_proxy.py``.

    EGRESS_ALLOW="pypi.org,*.pythonhosted.org" EGRESS_SESSION=<id> python3 egress_proxy.py [--listen 0.0.0.0:3128]
"""

import asyncio
import ipaddress
import json
import os
import socket
import sys
import time
from collections.abc import Awaitable, Callable, Iterable

DEFAULT_PORTS = frozenset({443})
MAX_CONNECTIONS = 64
IDLE_SECONDS = 300
MAX_HEADER_BYTES = 8192

#: The package registries and Git hosts of the ``registries`` mode (DE-5 plan). Host names to be re-verified before a real deployment.
REGISTRIES: tuple[str, ...] = (
    "pypi.org",
    "files.pythonhosted.org",
    "registry.npmjs.org",
    "registry.yarnpkg.com",
    "proxy.golang.org",
    "sum.golang.org",
    "index.crates.io",
    "static.crates.io",
    "crates.io",
    "repo.maven.apache.org",
    "repo1.maven.org",
    "plugins.gradle.org",
    "services.gradle.org",
    "rubygems.org",
    "repo.packagist.org",
    "github.com",
    "codeload.github.com",
    "objects.githubusercontent.com",
    "api.github.com",
    "nodejs.org",
    "static.rust-lang.org",
    "go.dev",
    "dl.google.com",
)

Resolver = Callable[[str, int], Awaitable[list[str]]]


def host_allowed(host: str, allow: Iterable[str]) -> bool:
    """Exact names and ``*.suffix`` entries only; an address literal is never allowed, whatever the list says."""
    name = host.rstrip(".").lower()
    try:
        ipaddress.ip_address(name.strip("[]"))
        return False
    except ValueError:
        pass
    for entry in allow:
        entry = entry.strip().lower()
        if not entry:
            continue
        if entry.startswith("*."):
            if name.endswith(entry[1:]) and len(name) > len(entry) - 1:
                return True
        elif name == entry:
            return True
    return False


def address_allowed(address: str) -> bool:
    """Only public unicast addresses. ``is_global`` already excludes private, loopback, link-local, shared (CGNAT), reserved and documentation ranges."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped  # ::ffff:10.0.0.1 is 10.0.0.1
    return ip.is_global and not ip.is_multicast


async def system_resolver(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


class EgressProxy:
    def __init__(
        self,
        allow: Iterable[str],
        *,
        session: str = "",
        ports: Iterable[int] = DEFAULT_PORTS,
        resolver: Resolver = system_resolver,
        log: Callable[[dict[str, object]], None] | None = None,
        idle_s: float = IDLE_SECONDS,
        address_ok: Callable[[str], bool] | None = None,
    ) -> None:
        self._address_ok = address_ok or address_allowed
        self.allow = tuple(allow)
        self.session = session
        self.ports = frozenset(ports)
        self._resolve = resolver
        self._log = log or (lambda row: print(json.dumps(row), flush=True))
        self._idle = idle_s
        self._active = 0

    def _record(
        self, host: str, verdict: str, up: int = 0, down: int = 0, started: float | None = None
    ) -> None:
        self._log(
            {
                "at": round(time.time(), 3),
                "session": self.session,
                "host": host[:253],
                "verdict": verdict,
                "bytes_up": up,
                "bytes_down": down,
                "seconds": round(time.monotonic() - started, 2) if started else 0,
            }
        )

    async def serve(self, host: str, port: int) -> asyncio.AbstractServer:
        return await asyncio.start_server(self._handle, host, port, limit=MAX_HEADER_BYTES)

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        started = time.monotonic()
        target = ""
        try:
            request = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=15)
        except (
            asyncio.IncompleteReadError,
            asyncio.LimitOverrunError,
            TimeoutError,
            ConnectionError,
        ):
            writer.close()
            return
        try:
            method, authority, _ = request.split(b"\r\n", 1)[0].decode("latin-1").split(" ", 2)
        except ValueError:
            await self._refuse(writer, 400, "bad request")
            return
        if method.upper() != "CONNECT":
            await self._refuse(writer, 405, "only CONNECT is supported")
            return
        host, _, port_text = authority.rpartition(":")
        host = host.strip("[]")
        target = host
        if not port_text.isdigit() or int(port_text) not in self.ports:
            self._record(host, "port_refused")
            await self._refuse(writer, 403, "port not allowed")
            return
        if not host_allowed(host, self.allow):
            self._record(host, "host_refused")
            await self._refuse(writer, 403, "host not allowed")
            return
        if self._active >= MAX_CONNECTIONS:
            self._record(host, "busy")
            await self._refuse(writer, 503, "too many connections")
            return
        try:
            addresses = await asyncio.wait_for(self._resolve(host, int(port_text)), timeout=10)
        except (OSError, TimeoutError):
            self._record(host, "dns_failed")
            await self._refuse(writer, 502, "could not resolve the host")
            return
        public = [a for a in addresses if self._address_ok(a)]
        if not addresses or len(public) != len(addresses):
            self._record(host, "address_refused")  # any non-public answer refuses the whole name
            await self._refuse(writer, 403, "address not allowed")
            return
        self._active += 1
        up = down = 0
        try:
            try:
                upstream_reader, upstream_writer = await asyncio.wait_for(
                    asyncio.open_connection(public[0], int(port_text)), timeout=15
                )
            except (OSError, TimeoutError):
                self._record(host, "connect_failed")
                await self._refuse(writer, 502, "could not connect")
                return
            writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            await writer.drain()

            async def pump(
                src: asyncio.StreamReader, dst: asyncio.StreamWriter, counter: list[int]
            ) -> None:
                while data := await asyncio.wait_for(src.read(65536), timeout=self._idle):
                    counter[0] += len(data)
                    dst.write(data)
                    await dst.drain()

            sent, received = [0], [0]
            tasks = [
                asyncio.create_task(pump(reader, upstream_writer, sent)),
                asyncio.create_task(pump(upstream_reader, writer, received)),
            ]
            _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            up, down = sent[0], received[0]
            upstream_writer.close()
            self._record(host, "allowed", up, down, started)
        finally:
            self._active -= 1
            writer.close()
            _ = target

    @staticmethod
    async def _refuse(writer: asyncio.StreamWriter, status: int, why: str) -> None:
        body = why.encode()
        writer.write(
            f"HTTP/1.1 {status} {why}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
            + body
        )
        try:
            await writer.drain()
        finally:
            writer.close()


async def main(argv: list[str]) -> None:
    listen = "0.0.0.0:3128"
    if "--listen" in argv:
        listen = argv[argv.index("--listen") + 1]
    host, _, port = listen.rpartition(":")
    allow = [h for h in os.environ.get("EGRESS_ALLOW", "").split(",") if h.strip()]
    proxy = EgressProxy(allow, session=os.environ.get("EGRESS_SESSION", ""))
    server = await proxy.serve(host, int(port))
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
