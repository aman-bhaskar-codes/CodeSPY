# ruff: noqa: E501
"""Where a repository is entered from the outside, read from per-file facts (ADR 0013).

Each rule is a small function over facts and says which kind of entrypoint it found: an HTTP route, a command-line
program, a queue consumer, a scheduled job, an event handler, a UI page (Next.js file routes) or, when nothing else
exists, what a library exports. Static only: no rule runs or loads the code.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from app.analyzers.graph.build import FileEntry
from app.domain.source_ranges import SourceRangeV1

Kind = Literal[
    "http_route", "cli", "worker", "scheduled", "event_handler", "ui_route", "library_export"
]
MAX_LIBRARY_EXPORTS = 40

WORKER = re.compile(
    r"(^|\.)(shared_task|task|celery_task)\b|KafkaListener|RabbitListener|SqsListener|JmsListener|StreamListener|BullProcessor|Processor\b"
)
SCHEDULED = re.compile(r"Scheduled|(^|\.)(periodic_task|scheduled|cron)\b|\bCron\b|@?Schedule\(")
EVENT = re.compile(
    r"EventListener|TransactionalEventListener|(^|\.)(subscribe|receiver|event_handler|on_event)\b|\bSubscribe\b"
)
NEXT_PAGES = re.compile(r"(?:^|/)pages/((?!api/)(?!_)(?:[^/]+/)*[^/]+)\.(?:tsx?|jsx?)$")
NEXT_APP = re.compile(r"(?:^|/)app/((?:[^/]+/)*)page\.(?:tsx?|jsx?)$")
_PARAM = re.compile(r"^(?:\{.*\}|<.*>|:.*|\[.*\]|\*.*)$")
_VERSION = re.compile(r"^v\d+$")


@dataclass(frozen=True)
class Entrypoint:
    kind: Kind
    #: Stable within a repository: ``GET /orders``, ``cmd/shop/main.go:main``.
    key: str
    name: str
    path: str
    range: SourceRangeV1
    #: The qualified name (or bare name) of what runs first, when the facts say.
    handler: str | None
    #: What the entrypoint belongs to; entrypoints with the same group seed one feature.
    group: str
    properties: dict[str, str | int | bool] = field(default_factory=dict)


def route_group(path: str) -> str:
    """``/api/v1/orders/{id}`` -> ``orders``: the first segment that is not a prefix, version or parameter."""
    for segment in [s for s in path.split("/") if s]:
        if (
            segment.lower() in {"api", "rest", "public", "internal"}
            or _VERSION.match(segment)
            or _PARAM.match(segment)
        ):
            continue
        return re.sub(r"[^A-Za-z0-9_-]+", "-", segment).strip("-").lower() or "root"
    return "root"


def _routes(entry: FileEntry) -> list[Entrypoint]:
    found: list[Entrypoint] = []
    for route in entry.facts.routes:
        webhook = "webhook" in route.path.lower() or "webhook" in (route.handler or "").lower()
        found.append(
            Entrypoint(
                kind="event_handler" if webhook else "http_route",
                key=f"{route.method} {route.path}",
                name=f"{route.method} {route.path}",
                path=entry.path,
                range=route.range,
                handler=None if route.handler in {None, "<anonymous>"} else route.handler,
                group="webhooks" if webhook else route_group(route.path),
                properties={
                    "framework": route.framework,
                    "method": route.method,
                    "route": route.path,
                },
            )
        )
    return found


def _decorated(entry: FileEntry) -> list[Entrypoint]:
    found: list[Entrypoint] = []
    for symbol in entry.facts.symbols:
        if symbol.kind not in {"function", "method"}:
            continue
        for decorator in symbol.decorators:
            kind: Kind | None = (
                "scheduled" if SCHEDULED.search(decorator)
                else "event_handler" if EVENT.search(decorator)
                else "worker" if WORKER.search(decorator)
                else None
            )  # fmt: skip
            if kind is None:
                continue
            owner = (symbol.container or entry.path).rsplit(".", 1)[-1]
            found.append(
                Entrypoint(
                    kind=kind,
                    key=f"{entry.path}:{symbol.qualified_name}",
                    name=f"{symbol.name} ({kind.replace('_', ' ')})",
                    path=entry.path,
                    range=symbol.range,
                    handler=symbol.qualified_name,
                    group=owner.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower(),
                    properties={"decorator": decorator[:80]},
                )
            )
            break
    return found


def _cli(entry: FileEntry) -> list[Entrypoint]:
    found: list[Entrypoint] = []
    path = entry.path
    for symbol in entry.facts.symbols:
        if symbol.name != "main" or symbol.kind not in {"function", "method"}:
            continue
        reason: str | None = None
        if entry.language == "go" and symbol.kind == "function":
            reason = "package main"
        elif (
            entry.language == "rust"
            and symbol.kind == "function"
            and re.search(r"(^|/)src/(main\.rs|bin/[^/]+\.rs)$", path)
        ):
            reason = "binary target"
        elif entry.language == "java" and symbol.kind == "method" and "static" in symbol.modifiers:
            reason = "public static void main"
        if reason is None:
            continue
        directory = path.rsplit("/", 1)[0] if "/" in path else ""
        name = (
            directory.rsplit("/", 1)[-1]
            if directory and directory.rsplit("/", 1)[-1] not in {"src", "main", "bin"}
            else path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        ) or "main"
        found.append(
            Entrypoint(
                kind="cli",
                key=f"{path}:main",
                name=f"{name} (command)",
                path=path,
                range=symbol.range,
                handler=symbol.qualified_name,
                group=name.lower(),
                properties={"signal": reason},
            )
        )
    if path.rsplit("/", 1)[-1] == "__main__.py":  # a Python package that can be run with -m
        directory = path.rsplit("/", 1)[0] if "/" in path else "main"
        whole = SourceRangeV1(
            start_byte=0, end_byte=0, start_line=1, end_line=1, start_col=0, end_col=0
        )
        found.append(
            Entrypoint(
                kind="cli",
                key=f"{path}:__main__",
                name=f"{directory.rsplit('/', 1)[-1]} (python -m)",
                path=path,
                range=whole,
                handler=None,
                group=directory.rsplit("/", 1)[-1].lower(),
                properties={"signal": "__main__.py"},
            )
        )
    return found


def _ui(entry: FileEntry) -> list[Entrypoint]:
    match = NEXT_PAGES.search(entry.path) or NEXT_APP.search(entry.path)
    if match is None:
        return []
    route = (
        "/" + match.group(1).removesuffix("index").strip("/")
        if match.re is NEXT_PAGES
        else "/" + match.group(1).strip("/")
    )
    route = route if route != "/" else "/"
    whole = SourceRangeV1(
        start_byte=0, end_byte=0, start_line=1, end_line=1, start_col=0, end_col=0
    )
    return [
        Entrypoint(
            kind="ui_route",
            key=f"page {route}",
            name=f"page {route}",
            path=entry.path,
            range=whole,
            handler=None,
            group=route_group(route),
            properties={"route": route, "framework": "nextjs"},
        )
    ]


def _library(files: Sequence[FileEntry]) -> list[Entrypoint]:
    """What a library exports, taken from its shallowest package root. Used only when nothing else enters the code."""
    roots = [
        f
        for f in files
        if re.search(r"(^|/)(lib\.rs|index\.(?:js|ts|mjs)|__init__\.py)$", f.path)
        and f.facts.exports
    ]
    if not roots:
        return []
    shallowest = min(f.path.count("/") for f in roots)
    out: list[Entrypoint] = []
    for entry in sorted(
        (f for f in roots if f.path.count("/") == shallowest), key=lambda f: f.path
    ):
        package = (
            entry.path.rsplit("/", 1)[0].rsplit("/", 1)[-1]
            if "/" in entry.path
            else entry.path.rsplit(".", 1)[0]
        )
        for export in entry.facts.exports:
            if len(out) >= MAX_LIBRARY_EXPORTS:
                return out
            out.append(
                Entrypoint(
                    kind="library_export",
                    key=f"{entry.path}:{export.name}",
                    name=f"{export.name} (export)",
                    path=entry.path,
                    range=export.range,
                    handler=export.name,
                    group=package.lower() or "library",
                    properties={"export": export.kind},
                )
            )
    return out


def detect_entrypoints(files: Sequence[FileEntry]) -> list[Entrypoint]:
    found: list[Entrypoint] = []
    for entry in sorted(files, key=lambda f: f.path):
        found += _routes(entry)
        found += _decorated(entry)
        found += _cli(entry)
        found += _ui(entry)
    if not found:
        found = _library(files)
    unique: dict[tuple[str, str], Entrypoint] = {}
    for item in found:
        unique.setdefault((item.kind, item.key), item)
    return sorted(unique.values(), key=lambda e: (e.kind, e.path, e.range.start_byte, e.key))
