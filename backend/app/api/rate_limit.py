# ruff: noqa: E501
"""A small in-process rate limiter for the HTTP API (token buckets by route class).

It bounds sign-in attempts, uploads and imports, analysis starts, searches and everything else a caller
can do in a minute, so one client cannot hammer the service. The buckets live in this process: with
several API processes each has its own, so the limit is per process, and a limiter in front of the
service (a CDN or firewall rule) is still the place to stop volume attacks. The agent has its own
database-backed limits as well. Behind a proxy the address is the proxy's unless it is configured to
pass the client's.
"""

import math
import re
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass

MAX_KEYS = 20_000


@dataclass(frozen=True)
class Rule:
    #: Most requests in a burst.
    capacity: float
    #: Requests given back each second.
    per_second: float


#: Route classes, most specific first. ``key`` says whom the bucket belongs to: the signed-in person or the address.
CLASSES: dict[str, Rule] = {
    "auth": Rule(20, 20 / 60),  # sign-in start and callback: twenty a minute
    "heavy": Rule(
        30, 30 / 60
    ),  # uploads, imports, analyses, scans, indexes, reports, investigations
    "search": Rule(120, 120 / 60),
    "write": Rule(200, 120 / 60),  # any other mutation
    "read": Rule(600, 300 / 60),
}
_AUTH = re.compile(r"^/api/v1/auth/")
_HEAVY = re.compile(
    r"^/api/v1/(?:github-imports|repositories(?:/[^/]+)?/(?:uploads|github-acquisitions|analyses|scans|ast-facts|investigations)"
    r"|repositories/[^/]+/snapshots/[^/]+/(?:indexes|scans|architecture-reports|embed-jobs|index-jobs|scan-jobs)"
    r"|uploads|submissions/[^/]+/content)"
)
_SEARCH = re.compile(r"/(?:search|context)/")
EXEMPT = ("/health/", "/api/v1/webhooks/github")


def classify(method: str, path: str) -> str | None:
    if path.startswith(EXEMPT):
        return None
    if _AUTH.match(path):
        return "auth"
    if method in {"POST", "PUT", "DELETE", "PATCH"}:
        if _HEAVY.match(path):
            return "heavy"
        if _SEARCH.search(path):
            return "search"
        return "write"
    return "read"


class RateLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self._buckets: OrderedDict[tuple[str, str], tuple[float, float]] = OrderedDict()

    def take(self, klass: str, who: str) -> int | None:
        """Take one request from the caller's bucket. None when allowed, else the seconds to wait."""
        rule = CLASSES[klass]
        now = self.clock()
        key = (klass, who)
        tokens, stamp = self._buckets.pop(key, (rule.capacity, now))
        tokens = min(rule.capacity, tokens + (now - stamp) * rule.per_second)
        if tokens < 1:
            self._buckets[key] = (tokens, now)
            return max(1, math.ceil((1 - tokens) / rule.per_second))
        self._buckets[key] = (tokens - 1, now)
        while len(self._buckets) > MAX_KEYS:
            self._buckets.popitem(last=False)  # forget the longest-idle caller
        return None
