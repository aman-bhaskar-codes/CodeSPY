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


class RequestIdMiddleware:
    """Pure ASGI, so it also covers streaming and server-sent responses without buffering."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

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
