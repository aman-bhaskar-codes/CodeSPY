# ruff: noqa: E501
"""The host's end of the container's Git credential relay (GH-2).

``docker exec -i <container> python3 git_credential_helper.py --serve`` runs the relay inside the container (see that file); this reads its requests, one JSON line at a
time, asks the session's broker, and writes the answers back. It is the only path a token takes: a pipe between two processes, never a file or a network port. If the
broker fails the helper is told so (and git then fails to authenticate); a failure never produces a token.
"""

import asyncio
import contextlib
import json
from collections.abc import Awaitable, Callable

Handler = Callable[[dict[str, str]], Awaitable[dict[str, str]]]


class CredentialRelay:
    def __init__(self, docker_bin: str, container: str, handler: Handler, helper_path: str) -> None:
        self._docker, self._container, self._handler = docker_bin, container, handler
        self._helper = helper_path
        self._proc: asyncio.subprocess.Process | None = None
        self._reader: asyncio.Task[None] | None = None
        self._jobs: set[asyncio.Task[None]] = set()

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    async def start(self) -> None:
        self._proc = await asyncio.create_subprocess_exec(
            self._docker, "exec", "-i", self._container, "python3", self._helper, "--serve",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )  # fmt: skip
        self._reader = asyncio.create_task(self._read())

    async def stop(self) -> None:
        if self._reader is not None:
            self._reader.cancel()
        for job in list(self._jobs):
            job.cancel()
        if self._proc is not None and self._proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                self._proc.kill()
            with contextlib.suppress(Exception):
                await self._proc.wait()
        await asyncio.gather(
            *([self._reader] if self._reader else []), *self._jobs, return_exceptions=True
        )
        self._proc = self._reader = None

    async def _read(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        while line := await self._proc.stdout.readline():
            try:
                message = json.loads(line)
                number, request = int(message["id"]), dict(message["request"])
            except (ValueError, KeyError, TypeError):
                continue
            job = asyncio.create_task(self._answer(number, request))
            self._jobs.add(job)
            job.add_done_callback(self._jobs.discard)

    async def _answer(self, number: int, request: dict[str, str]) -> None:
        try:
            reply = await self._handler(request)
        except Exception:
            reply = {"error": "broker_failed"}
        assert self._proc is not None and self._proc.stdin is not None
        with contextlib.suppress(ConnectionError, RuntimeError, OSError):
            self._proc.stdin.write((json.dumps({"id": number, "reply": reply}) + "\n").encode())
            await self._proc.stdin.drain()
