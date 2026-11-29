# ruff: noqa: E501
"""The session's changes laid over the published graph (ADR 0013, decision 5).

A published analysis is the repository as the session started. As the agent edits, the graph would go on describing
the old code. The overlay fixes that without touching the published run: for each file the session added, changed or
deleted, it re-reads the file from the workspace, extracts its facts again (in an isolated process, with the same
extractors, static only) and builds the graph from the base facts with those files replaced. A deleted file's
declarations disappear; a changed file's new ones appear; anything that could not be refreshed (too many changes at
once, an unsupported language, an extraction failure) keeps its old nodes and is marked ``stale``. Nothing is stored:
the overlay is derived from the workspace each time and belongs to its session alone.
"""

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from hashlib import sha256
from uuid import UUID, uuid5

from app.analyzers.facts import FACT_LANGUAGES
from app.analyzers.facts_process import extract_facts_isolated
from app.analyzers.graph.build import FileEntry
from app.analyzers.registry import FACT_DIALECTS
from app.contracts.ast_facts import FileFactsV1
from app.contracts.structure import AnalysisBudget, SourceUnitV1
from app.services.knowledge_graph.facts_source import build_from_facts
from app.services.knowledge_graph.projection import KgGraph

MAX_REFRESH_FILES = (
    40  # files re-extracted per rebuild; further changed files stay stale until the next one
)
MAX_FILE_BYTES = 2 * 1024 * 1024
FILE_SECONDS = 5
NAMESPACE = UUID("6f0d1b52-0c1c-4a7e-9a0e-5a1a6f3b9c21")

Reader = Callable[[str], Awaitable[bytes | None]]
Extractor = Callable[[SourceUnitV1], Awaitable[FileFactsV1]]


async def isolated_extractor(unit: SourceUnitV1) -> FileFactsV1:
    """Extract one file's facts in a separate process with a deadline (blocking work off the event loop)."""

    def run() -> FileFactsV1:
        return extract_facts_isolated(
            unit, AnalysisBudget(wall_seconds=float(FILE_SECONDS * 2)), FILE_SECONDS
        )

    return await asyncio.to_thread(run)


@dataclass
class OverlayState:
    """What the overlay did: which changed files are fresh, stale, gone or beyond its reach."""

    added: set[str] = field(default_factory=set)
    modified: set[str] = field(default_factory=set)
    removed: set[str] = field(default_factory=set)
    stale: set[str] = field(default_factory=set)
    ignored: set[str] = field(default_factory=set)  # changed, but not source this graph describes

    @property
    def refreshed(self) -> int:
        return len(self.added) + len(self.modified)


async def apply_overlay(
    run_id: UUID,
    base: Sequence[FileEntry],
    inventory: Sequence[str],
    changes: Mapping[str, str],
    read: Reader,
    extract: Extractor = isolated_extractor,
    *,
    limit: int = MAX_REFRESH_FILES,
) -> tuple[list[FileEntry], list[str], OverlayState]:
    """The base files and inventory with the session's changes applied, and what was done with each."""
    state = OverlayState()
    entries = {e.path: e for e in base}
    paths = set(inventory) | set(entries)
    budget = limit
    for path, kind in sorted(changes.items()):
        language = (
            FACT_DIALECTS.get("." + path.rsplit(".", 1)[-1].casefold())
            if "." in path.rsplit("/", 1)[-1]
            else None
        )
        known = path in entries
        if kind == "D":
            paths.discard(path)
            if known:
                del entries[path]
                state.removed.add(path)
            continue
        if language is None or language not in FACT_LANGUAGES:
            state.ignored.add(path)
            paths.add(path)
            continue
        paths.add(path)
        if budget <= 0:
            if known:
                state.stale.add(path)
            continue
        data = await read(path)
        if data is None or len(data) > MAX_FILE_BYTES:
            if known:
                state.stale.add(path)
            continue
        budget -= 1
        digest = sha256(data).hexdigest()
        try:
            unit = SourceUnitV1(
                file_id=uuid5(NAMESPACE, f"{run_id}:{path}:{digest}"),
                path=path,
                sha256=digest,
                data=data,
                language=language,
            )
            facts = await extract(unit)
        except (ValueError, TimeoutError, OSError):
            if known:
                state.stale.add(path)
            continue
        entries[path] = FileEntry(facts.file_id, path, language, facts)
        (state.modified if known else state.added).add(path)
    return sorted(entries.values(), key=lambda e: e.path), sorted(paths), state


def annotate(graph: KgGraph, state: OverlayState) -> KgGraph:
    """Mark what the session touched: changed declarations as such, and the stale ones as stale."""
    touched = state.added | state.modified
    for ident, node in list(graph.nodes.items()):
        path = node.file_path
        if path in touched:
            graph.nodes[ident] = node.model_copy(
                update={
                    "properties": {
                        **node.properties,
                        "overlay": "added" if path in state.added else "modified",
                    }
                }
            )
        elif path in state.stale:
            graph.nodes[ident] = node.model_copy(update={"stale": True})
    graph.overlay_refreshed = state.refreshed
    graph.overlay_stale = len(state.stale)
    graph.overlay_removed = len(state.removed)
    return graph


async def overlay_graph(
    run_id: UUID,
    base: Sequence[FileEntry],
    inventory: Sequence[str],
    manifests: Sequence[FileEntry],
    changes: Mapping[str, str],
    read: Reader,
    extract: Extractor = isolated_extractor,
    *,
    limit: int = MAX_REFRESH_FILES,
) -> tuple[KgGraph, OverlayState]:
    entries, paths, state = await apply_overlay(
        run_id, base, inventory, changes, read, extract, limit=limit
    )
    return annotate(build_from_facts(run_id, entries, paths, manifests), state), state


def mark_stale(graph: KgGraph, changes: Mapping[str, str]) -> KgGraph:
    """For a graph from the structural analysis, which cannot be rebuilt here: mark everything in a changed file stale."""
    state = OverlayState(stale=set(changes))
    graph = replace(graph, nodes=dict(graph.nodes))  # the published graph itself is never marked
    for ident, node in list(graph.nodes.items()):
        if node.file_path in state.stale:
            graph.nodes[ident] = node.model_copy(update={"stale": True})
    graph.overlay_stale = len(state.stale)
    return graph
