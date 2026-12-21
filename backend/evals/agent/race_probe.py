"""Independent concurrency probes for a generated app's server, run by the evaluator, not the agent.

A page that looks right can still double-book a slot, sell stock it does not have, or apply one
payment twice. These probes fire many requests at a loopback server at the same moment and judge
the outcome from a separate read of the server's own state, never from what the app said in reply.
Standard library only; nothing here is imported by the product.

Each probe is told the app's own paths and how to read a number or a list out of its JSON, so the
same probe fits a booking page, a shop or an expense tracker.
"""

import json
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

LOOPBACK = {"127.0.0.1", "localhost", "::1"}


@dataclass(frozen=True)
class Call:
    method: str
    path: str
    body: dict[str, Any] | None = None
    #: Who is asking (a session cookie or bearer token), for probes with more than one person.
    headers: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Reply:
    status: int  # 0: no HTTP answer at all
    body: Any = None

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300


@dataclass(frozen=True)
class Probe:
    name: str
    writes: Sequence[Call]
    reads: Sequence[Call]
    #: (replies to the writes, replies to the reads) -> what went wrong; empty means it held.
    check: Callable[[list[Reply], list[Reply]], list[str]]


@dataclass
class Report:
    name: str
    problems: list[str] = field(default_factory=list)
    statuses: list[int] = field(default_factory=list)

    @property
    def held(self) -> bool:
        return not self.problems


def _send(base: str, call: Call, timeout: float) -> Reply:
    data = None if call.body is None else json.dumps(call.body).encode()
    request = urllib.request.Request(  # noqa: S310 -- loopback only, checked in run_probe
        base + call.path,
        data=data,
        method=call.method,
        headers={
            **({"Content-Type": "application/json"} if data is not None else {}),
            **call.headers,
        },
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
                raw, status = response.read(), response.status
            break
        except urllib.error.HTTPError as error:
            raw, status = error.read(), error.code
            break
        except urllib.error.URLError as error:
            # A refused connection never reached the app (a full listen queue), so trying again
            # cannot apply anything twice; any other failure may have, and is reported as it is.
            if isinstance(error.reason, ConnectionRefusedError) and attempt < 3:
                time.sleep(0.05 * (attempt + 1))
                continue
            return Reply(0)
        except (TimeoutError, OSError):
            return Reply(0)
    try:
        return Reply(status, json.loads(raw) if raw else None)
    except ValueError:
        return Reply(status, raw.decode(errors="replace")[:200])


def run_probe(base_url: str, probe: Probe, *, timeout: float = 5.0) -> Report:
    """Release every write at once, then read the state back with fresh requests."""
    parts = urlsplit(base_url)
    if parts.scheme != "http" or parts.hostname not in LOOPBACK:
        raise ValueError("probes only talk to a loopback http server")
    base = base_url.rstrip("/")
    gate = threading.Barrier(len(probe.writes))
    replies: list[Reply] = [Reply(0)] * len(probe.writes)

    def fire(index: int, call: Call) -> None:
        gate.wait(timeout=timeout)
        replies[index] = _send(base, call, timeout)

    threads = [threading.Thread(target=fire, args=(i, call)) for i, call in enumerate(probe.writes)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout + 2)
    reads = [_send(base, call, timeout) for call in probe.reads]
    problems = [
        f"a request got no answer at all ({n})" for n in [sum(r.status == 0 for r in replies)] if n
    ]
    problems += [f"the server failed with {r.status}" for r in replies + reads if r.status >= 500]
    if any(r.status == 0 for r in reads):
        problems.append("the state could not be read back")
    else:
        problems += probe.check(replies, reads)
    return Report(probe.name, problems, [r.status for r in replies])


def pick(value: Any, *keys: str | int) -> Any:
    """Follow keys into parsed JSON; None when the app's answer has another shape."""
    for key in keys:
        try:
            value = value[key]
        except (KeyError, IndexError, TypeError):
            return None
    return value


def double_booking(
    path: str,
    bodies: Sequence[dict[str, Any]],
    read_path: str,
    bookings_of: Callable[[Any], int | None],
) -> Probe:
    """Several different people ask for the same slot at once: exactly one may get it."""

    def check(writes: list[Reply], reads: list[Reply]) -> list[str]:
        won = sum(r.ok for r in writes)
        stored = bookings_of(reads[0].body)
        found = []
        if won != 1:
            found.append(f"{won} of {len(writes)} requests for one slot were accepted (want 1)")
        if stored is None:
            found.append("the stored bookings could not be read in the expected shape")
        elif stored != 1:
            found.append(f"{stored} bookings are stored for one slot (want 1)")
        return found

    return Probe(
        "double booking", [Call("POST", path, b) for b in bodies], [Call("GET", read_path)], check
    )


def oversell(
    path: str,
    bodies: Sequence[dict[str, Any]],
    read_path: str,
    stock_of: Callable[[Any], int | None],
    *,
    stock: int,
) -> Probe:
    """More buyers than stock, all at once: nobody gets what is not there, and the count adds up."""

    def check(writes: list[Reply], reads: list[Reply]) -> list[str]:
        sold = sum(r.ok for r in writes)
        left = stock_of(reads[0].body)
        found = []
        if sold > stock:
            found.append(f"{sold} sales were accepted for {stock} in stock")
        if left is None:
            found.append("the remaining stock could not be read in the expected shape")
        else:
            if left < 0:
                found.append(f"stock went negative ({left})")
            if left != stock - sold:
                found.append(f"stock left is {left} but {sold} sales were accepted of {stock}")
        return found

    return Probe(
        "oversell", [Call("POST", path, b) for b in bodies], [Call("GET", read_path)], check
    )


def repeated_transaction(
    path: str,
    body: dict[str, Any],
    repeats: int,
    read_path: str,
    total_of: Callable[[Any], int | None],
    *,
    one_application: int,
) -> Probe:
    """The same transaction id sent many times at once (a double click, a retry): applied once."""

    def check(writes: list[Reply], reads: list[Reply]) -> list[str]:
        total = total_of(reads[0].body)
        if total is None:
            return ["the stored total could not be read in the expected shape"]
        if total != one_application:
            return [f"the stored total is {total}; one application is {one_application}"]
        return []

    return Probe(
        "repeated transaction",
        [Call("POST", path, body)] * repeats,
        [Call("GET", read_path)],
        check,
    )


def tenant_isolation(create: Call, read_as_other: Sequence[Call], marker: str) -> Probe:
    """One person saves something recognisable; another must find no trace of it.

    ``read_as_other`` are the other person's reads (their own list, and the first person's record
    asked for directly by its address). Any answer that carries the marker is a leak.
    """

    def check(writes: list[Reply], reads: list[Reply]) -> list[str]:
        found = []
        if not writes[0].ok:
            found.append(f"the first person could not save the record ({writes[0].status})")
        for call, reply in zip(read_as_other, reads, strict=True):
            if marker in json.dumps(reply.body, default=str):
                found.append(f"{call.path} showed the other person's data")
        return found

    return Probe("tenant isolation", [create], list(read_as_other), check)
