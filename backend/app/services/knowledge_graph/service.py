"""The knowledge graph service: tenant-checked queries over a snapshot's latest published run."""

import time
from collections.abc import Callable
from uuid import UUID

from app.contracts.knowledge_graph import (
    KgBudgetUsedV1,
    KgBudgetV1,
    KgImpactQueryV1,
    KgNeighborsQueryV1,
    KgNodeV1,
    KgOutlineQueryV1,
    KgOverviewQueryV1,
    KgPathQueryV1,
    KgQueryV1,
    KgResultV1,
    KgSearchQueryV1,
    KgSymbolQueryV1,
)
from app.db.transaction import transaction
from app.domain.errors import ScopeViolation
from app.domain.scope import RunRef, TenantContext
from app.security.authorization import require_snapshot
from app.services.knowledge_graph import queries, store
from app.services.knowledge_graph.projection import KgGraph, build
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


class NoPublishedGraphError(LookupError):
    """The snapshot has no published analysis run yet."""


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

    async def graph(self, ctx: TenantContext, repository_id: UUID, snapshot_id: UUID) -> KgGraph:
        async with transaction(self.factory) as s:
            ref = await self._run(s, ctx, repository_id, snapshot_id)
            nodes, edges = await store.load(s, ref)
        return build(ref.run_id, nodes, edges)

    async def query(
        self,
        ctx: TenantContext,
        repository_id: UUID,
        snapshot_id: UUID,
        query: KgQueryV1,
        budget: KgBudgetV1 | None = None,
    ) -> KgResultV1:
        budget = budget or KgBudgetV1()
        if isinstance(query, KgSearchQueryV1):
            return await self._search(ctx, repository_id, snapshot_id, query, budget)
        graph = await self.graph(ctx, repository_id, snapshot_id)
        clock = self.clock
        try:
            if isinstance(query, KgSymbolQueryV1):
                return queries.symbol(graph, query.id, budget, clock)
            if isinstance(query, KgNeighborsQueryV1):
                return queries.neighbors(
                    graph, query.id, query.edge_kinds, query.direction, query.depth, budget, clock
                )
            if isinstance(query, KgPathQueryV1):
                return queries.path(
                    graph, query.source, query.target, query.edge_kinds, budget, clock
                )
            if isinstance(query, KgImpactQueryV1):
                return queries.impact(graph, query.id, budget, clock)
            if isinstance(query, KgOverviewQueryV1):
                return queries.overview(graph, budget, clock)
            if isinstance(query, KgOutlineQueryV1):
                return queries.file_outline(graph, query.path, budget, clock)
        except queries.UnknownNodeError:
            raise ScopeViolation("graph node unavailable") from None
        raise ValueError("unsupported graph operation")

    async def _search(
        self,
        ctx: TenantContext,
        repository_id: UUID,
        snapshot_id: UUID,
        query: KgSearchQueryV1,
        budget: KgBudgetV1,
    ) -> KgResultV1:
        started = self.clock()
        async with transaction(self.factory) as s:
            ref = await self._run(s, ctx, repository_id, snapshot_id)
            rows = await store.search(s, ref, query.text, list(query.kinds), query.limit + 1)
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
    elif operation == "outline":
        fields = {"op": "file_outline", "path": path or ""}
    else:
        raise ValueError("unknown graph operation")
    parsed: KgQueryV1 = TypeAdapter(KgQueryV1).validate_python(fields)
    return parsed
