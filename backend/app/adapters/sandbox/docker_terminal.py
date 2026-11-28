"""An interactive shell in a Docker sandbox, attached to a pseudo-terminal on the host.

The container is the same as a command's (read-only root, no network, no capabilities, bounded
memory, processes and files); only its stdin and stdout are a terminal. Output is read as raw bytes
and handed on; nothing is stored. A shell ends when it exits, when it has lived or sat idle too
long, or when the workspace grows past its quota; then the container is killed and removed.
"""

import asyncio
import contextlib
import fcntl
import os
import pty
import struct
import termios
import time
from collections.abc import Awaitable, Callable

from app.contracts.workspace import TerminalSpecV1
from app.ports.sandbox import SandboxLimit

MAX_QUEUED_BYTES = 1024 * 1024
READ_CHUNK = 65536
WRITE_PATIENCE_S = 2.0
LIMIT_POLL_S = 0.5
DISK_POLL_S = 2.0


def set_window_size(fd: int, cols: int, rows: int) -> None:
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


class DockerTerminal:
    """The host end of the pseudo-terminal the container's shell is attached to."""

    def __init__(
        self,
        *,
        proc: asyncio.subprocess.Process,
        master: int,
        spec: TerminalSpecV1,
        kill: Callable[[], Awaitable[None]],
        disk_exceeded: Callable[[], Awaitable[bool]],
        after: Callable[[], Awaitable[None]],
    ) -> None:
        self._proc, self._master, self._spec = proc, master, spec
        self._kill, self._disk_exceeded, self._after = kill, disk_exceeded, after
        self._loop = asyncio.get_running_loop()
        self._queue: asyncio.Queue[bytes] = asyncio.Queue()
        self._queued = 0
        self._reading = False
        self._eof = False
        self._code: int | None = None
        self._ended_by: str | None = None
        self._closed = False
        self._last = self._started = time.monotonic()
        os.set_blocking(master, False)
        self._start_reading()
        self._tasks = [
            asyncio.create_task(self._reap()),
            asyncio.create_task(self._limits()),
        ]

    @property
    def exit_code(self) -> int | None:
        return self._code

    @property
    def ended_by(self) -> str | None:
        return self._ended_by

    # --- output -------------------------------------------------------------------------------

    def _start_reading(self) -> None:
        if not self._reading and not self._eof and self._master >= 0:
            self._loop.add_reader(self._master, self._on_readable)
            self._reading = True

    def _stop_reading(self) -> None:
        if self._reading:
            self._loop.remove_reader(self._master)
            self._reading = False

    def _on_readable(self) -> None:
        try:
            data = os.read(self._master, READ_CHUNK)
        except BlockingIOError:
            return
        except OSError:  # EIO: every other end of the terminal is closed
            data = b""
        if not data:
            self._eof = True
            self._stop_reading()
            self._queue.put_nowait(b"")
            return
        self._queued += len(data)
        self._queue.put_nowait(data)
        if self._queued >= MAX_QUEUED_BYTES:
            self._stop_reading()  # the consumer is behind: stop reading until it catches up

    async def read(self) -> bytes:
        data = await self._queue.get()
        if not data:
            self._queue.put_nowait(b"")  # the end stays the end for any later read
            return b""
        self._queued -= len(data)
        if self._queued < MAX_QUEUED_BYTES // 2:
            self._start_reading()
        return data

    # --- input --------------------------------------------------------------------------------

    async def write(self, data: bytes) -> None:
        if self._closed or self._eof:
            return
        self._last = time.monotonic()
        deadline = self._last + WRITE_PATIENCE_S
        view = memoryview(data)
        while view:
            try:
                written = os.write(self._master, view)
            except BlockingIOError:
                if time.monotonic() > deadline:
                    raise SandboxLimit("the terminal is not accepting input") from None
                await asyncio.sleep(0.01)
                continue
            except OSError:
                return  # the shell is gone
            view = view[written:]

    async def resize(self, cols: int, rows: int) -> None:
        if self._closed:
            return
        with contextlib.suppress(OSError):
            set_window_size(self._master, cols, rows)

    # --- ending -------------------------------------------------------------------------------

    async def _reap(self) -> None:
        code = await self._proc.wait()
        if self._ended_by is None:
            self._code = code
        await self._drain()

    async def _drain(self) -> None:
        """Let the last output reach the queue, then mark the end."""
        for _ in range(40):
            if self._eof:
                break
            await asyncio.sleep(0.05)
        if not self._eof:
            self._eof = True
            self._stop_reading()
            self._queue.put_nowait(b"")

    async def _limits(self) -> None:
        next_disk = time.monotonic() + DISK_POLL_S
        while self._proc.returncode is None:
            await asyncio.sleep(LIMIT_POLL_S)
            now = time.monotonic()
            why: str | None = None
            if now - self._started >= self._spec.lifetime_s:
                why = "lifetime"
            elif now - self._last >= self._spec.idle_s:
                why = "idle"
            elif now >= next_disk:
                next_disk = now + DISK_POLL_S
                if await self._disk_exceeded():
                    why = "disk"
            if why:
                self._ended_by = why
                await self._kill()
                return

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for task in self._tasks:
            if task is not asyncio.current_task():
                task.cancel()
        if self._proc.returncode is None:
            await self._kill()
            with contextlib.suppress(ProcessLookupError):
                self._proc.kill()
            await self._proc.wait()
        self._stop_reading()
        with contextlib.suppress(OSError):
            os.close(self._master)
        self._master = -1
        if not self._eof:
            self._eof = True
            self._queue.put_nowait(b"")
        await self._after()


def open_pty(spec: TerminalSpecV1) -> tuple[int, int]:
    """A pseudo-terminal of the requested size: ``(master, slave)``."""
    master, slave = pty.openpty()
    set_window_size(master, spec.cols, spec.rows)
    return master, slave


def become_controlling_terminal() -> None:
    """In the child, after ``setsid``: make stdin the terminal that window changes reach."""
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)
