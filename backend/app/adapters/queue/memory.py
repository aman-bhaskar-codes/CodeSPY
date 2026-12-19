"""An in-process queue for the single-host deployment.

The API and the worker share one process there, so a wake-up needs no network hop. Nothing here is
the source of truth: every job and its outbox row live in the database, and the recovery worker
re-queues anything whose wake-up was lost (a restart, a lease that ran out). Messages follow the
same contract as the SQS adapter: bounded body, a visibility timeout, explicit acknowledgement.
"""

import asyncio
import time
from collections import deque
from dataclasses import dataclass
from itertools import count

from app.ports.queue import Delivery

MAX_BODY = 4096
MAX_PENDING = 10_000
VISIBILITY = 120


@dataclass
class _Message:
    body: bytes
    visible_at: float = 0.0


class MemoryQueue:
    def __init__(self) -> None:
        self._ready: deque[int] = deque()
        self._messages: dict[int, _Message] = {}
        self._receipts: dict[str, int] = {}
        self._ids = count(1)
        self._wake = asyncio.Event()

    async def send(self, body: bytes) -> None:
        if not body or len(body) > MAX_BODY:
            raise ValueError("bounded queue message required")
        if len(self._messages) >= MAX_PENDING:
            raise ValueError("queue is full")
        number = next(self._ids)
        self._messages[number] = _Message(bytes(body))
        self._ready.append(number)
        self._wake.set()

    def _take(self, limit: int) -> list[Delivery]:
        now = time.monotonic()
        taken: list[Delivery] = []
        kept: deque[int] = deque()
        while self._ready and len(taken) < limit:
            number = self._ready.popleft()
            message = self._messages.get(number)
            if message is None:
                continue
            if message.visible_at > now:
                kept.append(number)
                continue
            message.visible_at = now + VISIBILITY
            receipt = f"{number}:{next(self._ids)}"
            self._receipts[receipt] = number
            taken.append(Delivery(body=message.body, receipt=receipt))
            kept.append(number)  # stays queued until acknowledged, as with SQS
        self._ready.extendleft(reversed(kept))
        return taken

    async def receive(self, max_messages: int = 1, *, wait_seconds: int = 20) -> list[Delivery]:
        if not 1 <= max_messages <= 2 or not 0 <= wait_seconds <= 20:
            raise ValueError("invalid receive bounds")
        deadline = time.monotonic() + wait_seconds
        while True:
            self._wake.clear()
            taken = self._take(max_messages)
            if taken or time.monotonic() >= deadline:
                return taken
            # a hidden message becomes visible by time alone, so poll at a short interval too
            try:
                async with asyncio.timeout(min(1.0, max(0.0, deadline - time.monotonic()))):
                    await self._wake.wait()
            except TimeoutError:
                pass

    async def extend(self, receipt: str, seconds: int) -> None:
        if not 0 <= seconds <= VISIBILITY:
            raise ValueError("invalid visibility bound")
        number = self._receipts.get(receipt)
        if number is not None and number in self._messages:
            self._messages[number].visible_at = time.monotonic() + seconds
            self._wake.set()

    async def ack(self, receipt: str) -> None:
        number = self._receipts.pop(receipt, None)
        if number is not None:
            self._messages.pop(number, None)
