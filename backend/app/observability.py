"""Request ids and structured logs.

A job is not given the request id (no schema or queue-envelope change): the API writes a
``job_queued`` line carrying both the request id and the job id when it queues a job, and the worker
puts the job id on every line it writes while handling that job, so the two are joined on job id.

Every request gets an id (a well-formed ``X-Request-ID`` from the caller, else a new one), returned
in the response header and attached to every log line written while it is handled. Log lines are
JSON, one per line, and carry identifiers only: an exception is described by its type and place
(``logging_safe.describe``), never its message, and the access line has the path without the query
string, which can hold tokens.
"""

import json
import logging
import re
import time
import uuid
from contextvars import ContextVar
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.logging_safe import describe

REQUEST_ID_HEADER = "x-request-id"
_VALID = re.compile(r"[A-Za-z0-9._-]{8,64}")
request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
#: The job a worker is handling; with ``codespy.jobs`` lines it ties a request id to its job.
job_id_var: ContextVar[str | None] = ContextVar("job_id", default=None)
job_log = logging.getLogger("codespy.jobs")
access_log = logging.getLogger("codespy.access")


BUCKETS = (0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)


class RequestMetrics:
    """In-process request counters and latency histogram in the Prometheus text format.

    Labels are the HTTP method, the route template (never the raw path, so ids cannot multiply
    series) and the status class. Counts are per process; scrape every replica.
    """

    def __init__(self) -> None:
        self.counts: dict[tuple[str, str, str], int] = {}
        self.buckets: dict[tuple[str, str], list[int]] = {}
        self.sums: dict[tuple[str, str], float] = {}

    def observe(self, method: str, route: str, status: int, seconds: float) -> None:
        key = (method, route, f"{status // 100}xx")
        self.counts[key] = self.counts.get(key, 0) + 1
        hist = (method, route)
        row = self.buckets.setdefault(hist, [0] * (len(BUCKETS) + 1))
        for i, bound in enumerate(BUCKETS):
            if seconds <= bound:
                row[i] += 1
        row[-1] += 1
        self.sums[hist] = self.sums.get(hist, 0.0) + seconds

    def render(self) -> str:
        lines = ["# TYPE codespy_http_requests_total counter"]
        for (method, route, cls), n in sorted(self.counts.items()):
            label = f'method="{method}",route="{route}",status="{cls}"'
            lines.append(f"codespy_http_requests_total{{{label}}} {n}")
        lines.append("# TYPE codespy_http_request_seconds histogram")
        for (method, route), row in sorted(self.buckets.items()):
            label = f'method="{method}",route="{route}"'
            for bound, n in zip(BUCKETS, row, strict=False):
                lines.append(f'codespy_http_request_seconds_bucket{{{label},le="{bound}"}} {n}')
            lines.append(f'codespy_http_request_seconds_bucket{{{label},le="+Inf"}} {row[-1]}')
            lines.append(
                f"codespy_http_request_seconds_sum{{{label}}} {self.sums[(method, route)]:.6f}"
            )
            lines.append(f"codespy_http_request_seconds_count{{{label}}} {row[-1]}")
        return "\n".join(lines) + "\n"


class RequestIdMiddleware:
    """Pure ASGI, so it also covers streaming and server-sent responses without buffering."""

    def __init__(self, app: ASGIApp, metrics: RequestMetrics | None = None) -> None:
        self.app, self.metrics = app, metrics

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        supplied = dict(scope["headers"]).get(REQUEST_ID_HEADER.encode(), b"").decode("latin-1")
        rid = supplied if _VALID.fullmatch(supplied) else uuid.uuid4().hex
        token = request_id_var.set(rid)
        started = time.perf_counter()
        status = 500

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = [h for h in message["headers"] if h[0].lower() != b"x-request-id"]
                headers.append((b"x-request-id", rid.encode()))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            elapsed = time.perf_counter() - started
            if self.metrics is not None:
                route = getattr(scope.get("route"), "path", None) or "unmatched"
                self.metrics.observe(scope["method"], route, status, elapsed)
            access_log.info(
                "request",
                extra={
                    "method": scope["method"],
                    "path": scope["path"],
                    "status": status,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                },
            )
            request_id_var.reset(token)


class JsonFormatter(logging.Formatter):
    _EXTRA = ("method", "path", "status", "duration_ms", "operation", "job_id")

    def format(self, record: logging.LogRecord) -> str:
        line: dict[str, Any] = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created))
            + f".{int(record.msecs):03d}Z",
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        if (rid := request_id_var.get()) is not None:
            line["request_id"] = rid
        if (jid := job_id_var.get()) is not None:
            line["job_id"] = jid
        for key in self._EXTRA:
            if hasattr(record, key):
                line[key] = getattr(record, key)
        if record.exc_info and record.exc_info[1] is not None:
            line["error"] = describe(record.exc_info[1])
        return json.dumps(line, separators=(",", ":"), default=str)


def configure_logging(level: str = "info") -> None:
    """JSON lines on stderr for the application and the server; replaces earlier handlers."""
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logging.getLogger(name).handlers[:] = []
        logging.getLogger(name).propagate = True
    logging.getLogger("uvicorn.access").disabled = True  # the access line above replaces it
