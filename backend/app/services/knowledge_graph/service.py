# ruff: noqa: E501
"""The knowledge graph service: tenant-checked queries over a snapshot's latest published run."""

import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from app.analyzers.graph.build import FileEntry
from app.analyzers.scip_import import apply_precise_edges, decode_index, extract_precise_edges
from app.contracts.ast_facts import FileFactsV1
from app.contracts.knowledge_graph import (
    KgBudgetUsedV1,
    KgBudgetV1,
    KgEdgeV1,
    KgEntrypointsQueryV1,
    KgFeatureQueryV1,
    KgImpactQueryV1,
    KgNeighborsQueryV1,
    KgNodeV1,
    KgOutlineQueryV1,
    KgOverviewQueryV1,
    KgPathQueryV1,
    KgQueryV1,
    KgRepoMapQueryV1,
    KgResultV1,
    KgSearchQueryV1,
    KgSymbolQueryV1,
)
from app.db.transaction import transaction
from app.domain.errors import ScopeViolation
from app.domain.scope import RunRef, TenantContext
from app.security.authorization import require_snapshot
from app.services.knowledge_graph import queries, store
from app.services.knowledge_graph.facts_source import build_from_facts
from app.services.knowledge_graph.projection import KgGraph, build
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


class NoPublishedGraphError(LookupError):
    """The snapshot has no published analysis run yet."""


@dataclass
class BaseInputs:
    """The published analysis a graph is built from: a built graph or the files' facts."""

    origin: Literal["structural", "facts"]
    run_id: UUID
    graph: KgGraph | None
    entries: list[FileEntry]
    paths: list[str]
    manifests: list[FileEntry]
    #: Precise edges from stored indexes; they replace heuristic call edges when the graph is built.
    precise: list[KgEdgeV1] = field(default_factory=list)

    def build(self) -> KgGraph:
        graph = (
            self.graph
            if self.graph is not None
            else build_from_facts(self.run_id, self.entries, self.paths, self.manifests)
        )
        apply_precise_edges(graph, self.precise)
        return graph


def _precise(docs: list[object]) -> list[KgEdgeV1]:
    edges: list[KgEdgeV1] = []
    for doc in docs:
        items: list[object] = json.loads(doc) if isinstance(doc, str) else doc  # type: ignore[assignment]
        edges.extend(KgEdgeV1.model_validate(item) for item in items)
    return edges


class KnowledgeGraphService:
    def __init__(
        self,
        factory: async_sessionmaker[AsyncSession],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.factory = factory
        self.clock = clock

    async def _run(
        self, s: AsyncSession, ctx: TenantContext, repository_id: UUID, snapshot_id: UUID
    ) -> RunRef:
        await require_snapshot(s, ctx, repository_id, snapshot_id)
        run = await store.latest_published_run(s, ctx.org_id, repository_id, snapshot_id)
        if run is None:
            raise NoPublishedGraphError(str(snapshot_id))
        return RunRef(org_id=ctx.org_id, snapshot_id=snapshot_id, run_id=run)

    async def inputs(
        self,
        ctx: TenantContext,
        repository_id: UUID,
        snapshot_id: UUID,
        source: Literal["auto", "structural", "facts"] = "auto",
    ) -> "BaseInputs":
        """What the graph of a snapshot is built from. ``auto`` prefers the structural analysis
        (a small profile) and falls back to the facts, which cover every language."""
        async with transaction(self.factory) as s:
            await require_snapshot(s, ctx, repository_id, snapshot_id)
            run = (
                None
                if source == "facts"
                else await store.latest_published_run(s, ctx.org_id, repository_id, snapshot_id)
            )
            if run is not None:
                ref = RunRef(org_id=ctx.org_id, snapshot_id=snapshot_id, run_id=run)
                nodes, edges = await store.load(s, ref)
                precise = _precise(await store.load_precise(s, ctx.org_id, snapshot_id))
                return BaseInputs("structural", run, build(run, nodes, edges), [], [], [], precise)
            if source == "structural":
                raise NoPublishedGraphError(str(snapshot_id))
            newest, docs, paths = await store.load_facts(s, ctx.org_id, repository_id, snapshot_id)
            precise = _precise(await store.load_precise(s, ctx.org_id, snapshot_id))
        if newest is None:
            raise NoPublishedGraphError(str(snapshot_id))
        entries: list[FileEntry] = []
        manifests: list[FileEntry] = []
        for doc in docs:
            facts = FileFactsV1.model_validate_json(
                doc if isinstance(doc, str) else json.dumps(doc)
            )
            entry = FileEntry(facts.file_id, facts.path, facts.language, facts)
            (manifests if facts.language == "manifest" else entries).append(entry)
        return BaseInputs("facts", newest, None, entries, paths, manifests, precise)

    async def import_scip(
        self,
        ctx: TenantContext,
        repository_id: UUID,
        snapshot_id: UUID,
        index_bytes: bytes,
        sources: dict[str, bytes],
    ) -> int:
        """Store the precise edges of a SCIP index for a snapshot (called where the sources are, by the analysis tier).

        The index is parsed under bounds and its edges are computed against the snapshot's own graph; an index naming
        nothing the graph holds stores zero edges. Returns the number of edges stored (0 if this index was stored before)."""
        index = decode_index(index_bytes)
        base = await self.inputs(ctx, repository_id, snapshot_id)
        edges, _report = extract_precise_edges(base.build(), index, sources)
        async with transaction(self.factory) as s:
            await require_snapshot(s, ctx, repository_id, snapshot_id)
            written = await store.save_precise(
                s,
                ctx.org_id,
                repository_id,
                snapshot_id,
                index.tool,
                index.tool_version,
                hashlib.sha256(index_bytes).hexdigest(),
                [e.model_dump(mode="json") for e in edges],
            )
        return len(edges) if written else 0

    async def graph(
        self,
        ctx: TenantContext,
        repository_id: UUID,
        snapshot_id: UUID,
        source: Literal["auto", "structural", "facts"] = "auto",
    ) -> tuple[KgGraph, Literal["structural", "facts"]]:
        base = await self.inputs(ctx, repository_id, snapshot_id, source)
        return base.build(), base.origin

    async def query(
        self,
        ctx: TenantContext,
        repository_id: UUID,
        snapshot_id: UUID,
        query: KgQueryV1,
        budget: KgBudgetV1 | None = None,
        source: Literal["auto", "structural", "facts"] = "auto",
    ) -> KgResultV1:
        budget = budget or KgBudgetV1()
        if isinstance(query, KgSearchQueryV1):
            return await self._search(ctx, repository_id, snapshot_id, query, budget, source)
        graph, origin = await self.graph(ctx, repository_id, snapshot_id, source)
        try:
            result = self.run_query(graph, query, budget)
        except queries.UnknownNodeError:
            raise ScopeViolation("graph node unavailable") from None
        return result.model_copy(update={"source": origin})

    def run_query(self, graph: KgGraph, query: KgQueryV1, budget: KgBudgetV1) -> KgResultV1:
        clock = self.clock
        if isinstance(query, KgSearchQueryV1):
            return queries.search(graph, query.text, list(query.kinds), query.limit, budget, clock)
        if isinstance(query, KgSymbolQueryV1):
            return queries.symbol(graph, query.id, budget, clock)
        if isinstance(query, KgNeighborsQueryV1):
            return queries.neighbors(
                graph, query.id, query.edge_kinds, query.direction, query.depth, budget, clock
            )
        if isinstance(query, KgPathQueryV1):
            return queries.path(graph, query.source, query.target, query.edge_kinds, budget, clock)
        if isinstance(query, KgImpactQueryV1):
            return queries.impact(graph, query.id, budget, clock)
        if isinstance(query, KgOverviewQueryV1):
            return queries.overview(graph, budget, clock)
        if isinstance(query, KgRepoMapQueryV1):
            return queries.repo_map(
                graph,
                query.budget_tokens,
                query.focus_paths,
                query.focus_symbols,
                query.focus_text,
                budget,
                clock,
            )
        if isinstance(query, KgFeatureQueryV1):
            return queries.feature(graph, query.id, budget, clock)
        if isinstance(query, KgEntrypointsQueryV1):
            return queries.entrypoints(graph, query.kinds, budget, clock)
        if isinstance(query, KgOutlineQueryV1):
            return queries.file_outline(graph, query.path, budget, clock)
        raise ValueError("unsupported graph operation")

    async def _search(
        self,
        ctx: TenantContext,
        repository_id: UUID,
        snapshot_id: UUID,
        query: KgSearchQueryV1,
        budget: KgBudgetV1,
        source: Literal["auto", "structural", "facts"] = "auto",
    ) -> KgResultV1:
        started = self.clock()
        if source == "facts":
            graph, origin = await self.graph(ctx, repository_id, snapshot_id, "facts")
            return self.run_query(graph, query, budget).model_copy(update={"source": origin})
        async with transaction(self.factory) as s:
            await require_snapshot(s, ctx, repository_id, snapshot_id)
            run = await store.latest_published_run(s, ctx.org_id, repository_id, snapshot_id)
            if run is None and source == "structural":
                raise NoPublishedGraphError(str(snapshot_id))
            ref = (
                RunRef(org_id=ctx.org_id, snapshot_id=snapshot_id, run_id=run)
                if run is not None
                else None
            )
            rows = (
                await store.search(s, ref, query.text, list(query.kinds), query.limit + 1)
                if ref is not None
                else []
            )
        if ref is None:  # no structural run: the facts graph answers
            graph, origin = await self.graph(ctx, repository_id, snapshot_id, "facts")
            return self.run_query(graph, query, budget).model_copy(update={"source": origin})
        # Reuse the node mapping of the read model so ids are identical to every other operation.
        graph = build(ref.run_id, rows, [])
        nodes: list[KgNodeV1] = [
            graph.nodes[graph.ids_by_local[r.local_id]]
            for r in rows
            if r.local_id in graph.ids_by_local
        ]  # in the database's rank order
        more = len(nodes) > query.limit
        return KgResultV1(
            operation="search",
            run_id=ref.run_id,
            nodes=nodes[: query.limit],
            truncated=more,
            truncation_reason="limit" if more else None,
            budget_used=KgBudgetUsedV1(
                nodes=min(len(nodes), query.limit),
                edges=0,
                visited=len(rows),
                elapsed_ms=int((self.clock() - started) * 1000),
            ),
        )


def parse_kg_query(
    operation: str,
    *,
    q: str | None,
    node: str | None,
    target: str | None,
    path: str | None,
    kinds: list[str],
    edge_kinds: list[str],
    direction: str,
    depth: int,
    limit: int,
) -> KgQueryV1:
    """The typed query for an operation name and its parameters; ValueError when they do not fit."""
    from pydantic import TypeAdapter

    fields: dict[str, object]
    if operation == "search":
        fields = {"op": "search", "text": q or "", "kinds": kinds, "limit": limit}
    elif operation == "symbol":
        fields = {"op": "symbol", "id": node or ""}
    elif operation == "neighbors":
        fields = {
            "op": "neighbors",
            "id": node or "",
            "edge_kinds": edge_kinds,
            "direction": direction,
            "depth": depth,
        }
    elif operation == "path":
        fields = {
            "op": "path",
            "source": node or "",
            "target": target or "",
            "edge_kinds": edge_kinds,
        }
    elif operation == "impact":
        fields = {"op": "impact", "id": node or ""}
    elif operation == "overview":
        fields = {"op": "overview"}
    elif operation == "repo_map":
        fields = {
            "op": "repo_map",
            "budget_tokens": limit if limit >= 200 else 2000,
            "focus_paths": [path] if path else [],
            "focus_symbols": [node] if node else [],
            "focus_text": q,
        }
    elif operation == "feature":
        fields = {"op": "feature", "id": node}
    elif operation == "entrypoints":
        fields = {"op": "entrypoints", "kinds": kinds}
    elif operation == "outline":
        fields = {"op": "file_outline", "path": path or ""}
    else:
        raise ValueError("unknown graph operation")
    parsed: KgQueryV1 = TypeAdapter(KgQueryV1).validate_python(fields)
    return parsed
