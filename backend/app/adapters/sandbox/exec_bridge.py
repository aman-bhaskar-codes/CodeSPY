# ruff: noqa: E501
"""A Unix socket on the host that leads, one connection at a time, to a Unix socket inside a container.

The dev container has no network and cannot share a socket file with the host on every platform (Docker
Desktop on macOS cannot connect to a socket created on a bind mount). So each connection to the bridge
starts ``docker exec -i <container> python3 -c RELAY <socket>`` and copies bytes between the two. The
gateway then talks to the bridge like to any server on a Unix socket. Nothing listens on a network port.
"""

import asyncio
import contextlib
import shutil
import tempfile
from pathlib import Path

# Runs inside the container: connect to the socket and copy stdin to it and it to stdout.
RELAY = r"""
import os, socket, sys, threading
target = sys.argv[1]
if target.startswith("tcp:"):  # tcp:<port> on the container's own loopback
    s = socket.create_connection(("127.0.0.1", int(target[4:])), timeout=5)
    s.settimeout(None)
else:
    s = socket.socket(socket.AF_UNIX)
    s.connect(target)
def up():
    try:
        while True:
            data = os.read(0, 65536)
            if not data:
                break
            s.sendall(data)
    except OSError:
        pass
    try:
        s.shutdown(socket.SHUT_WR)
    except OSError:
        pass
threading.Thread(target=up, daemon=True).start()
try:
    while True:
        data = s.recv(65536)
        if not data:
            break
        os.write(1, data)
except OSError:
    pass
"""


class ExecBridge:
    def __init__(self, docker_bin: str, container: str, inner_socket: str) -> None:
        self._docker = docker_bin
        self._container = container
        self._inner = inner_socket
        self._dir: Path | None = None
        self._server: asyncio.AbstractServer | None = None
        self._tasks: set[asyncio.Task[None]] = set()

    @property
    def path(self) -> str:
        assert self._dir is not None, "not started"
        return str(self._dir / "b.sock")

    @property
    def started(self) -> bool:
        return self._server is not None

    async def start(self) -> str:
        # A short directory name: a Unix socket path is limited to about 100 bytes.
        self._dir = Path(tempfile.mkdtemp(prefix="cs"))
        self._dir.chmod(0o700)
        self._server = await asyncio.start_unix_server(self._serve, path=self.path)
        return self.path

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        if self._dir is not None:
            shutil.rmtree(self._dir, ignore_errors=True)
            self._dir = None

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        assert task is not None
        self._tasks.add(task)
        proc: asyncio.subprocess.Process | None = None
        try:
            proc = await asyncio.create_subprocess_exec(
                self._docker,
                "exec",
                "-i",
                self._container,
                "python3",
                "-c",
                RELAY,
                self._inner,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            assert proc.stdin is not None and proc.stdout is not None
            stdin, stdout = proc.stdin, proc.stdout

            async def up() -> None:
                while data := await reader.read(65536):
                    stdin.write(data)
                    await stdin.drain()
                stdin.close()

            async def down() -> None:
                while data := await stdout.read(65536):
                    writer.write(data)
                    await writer.drain()

            _, pending = await asyncio.wait(
                [asyncio.create_task(up()), asyncio.create_task(down())],
                return_when=asyncio.FIRST_COMPLETED,
            )
            for t in pending:
                t.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
        except (OSError, ConnectionError, asyncio.CancelledError):
            pass
        finally:
            if proc is not None and proc.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()
                with contextlib.suppress(Exception):
                    await proc.wait()
            writer.close()
            self._tasks.discard(task)
