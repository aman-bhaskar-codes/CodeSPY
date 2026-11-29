# ruff: noqa: E501
"""The agent's view of the knowledge graph: one session's tenant, repository and snapshot, bound once."""

from typing import Literal
from uuid import UUID

from app.contracts.knowledge_graph import KgBudgetV1, KgQueryV1, KgResultV1
from app.db.transaction import transaction
from app.domain.errors import ScopeViolation
from app.domain.scope import TenantContext
from app.models.tables import evidence_records, source_files
from app.services.agent.tools.ports import EvidenceView
from app.services.knowledge_graph import queries
from app.services.knowledge_graph.projection import KgGraph
from app.services.knowledge_graph.service import KnowledgeGraphService
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


class BoundGraph:
    """Queries for one session. The graph of a published run never changes, so it is built once and kept."""

    def __init__(
        self,
        factory: async_sessionmaker[AsyncSession],
        ctx: TenantContext,
        repository_id: UUID,
        snapshot_id: UUID,
        service: KnowledgeGraphService | None = None,
    ) -> None:
        self.factory = factory
        self.ctx, self.repository_id, self.snapshot_id = ctx, repository_id, snapshot_id
        self.service = service or KnowledgeGraphService(factory)
        self._cached: tuple[KgGraph, Literal["structural", "facts"]] | None = None

    async def _graph(self) -> tuple[KgGraph, Literal["structural", "facts"]]:
        if self._cached is None:
            self._cached = await self.service.graph(self.ctx, self.repository_id, self.snapshot_id)
        return self._cached

    async def query(self, query: KgQueryV1) -> KgResultV1:
        graph, origin = await self._graph()
        try:
            result = self.service.run_query(graph, query, KgBudgetV1())
        except queries.UnknownNodeError:
            raise ScopeViolation("graph node unavailable") from None
        return result.model_copy(update={"source": origin})

    async def evidence(self, evidence_id: UUID) -> EvidenceView | None:
        t = evidence_records
        async with transaction(self.factory) as s:
            row = (
                (
                    await s.execute(
                        select(
                            t.c.id,
                            t.c.provider_name,
                            t.c.provider_version,
                            t.c.operation,
                            t.c.basis,
                            t.c.coverage_status,
                            t.c.limitations,
                            t.c.start_line,
                            t.c.end_line,
                            source_files.c.path,
                        )
                        .select_from(
                            t.outerjoin(
                                source_files,
                                (source_files.c.org_id == t.c.org_id)
                                & (source_files.c.snapshot_id == t.c.snapshot_id)
                                & (source_files.c.id == t.c.file_id),
                            )
                        )
                        .where(
                            t.c.org_id == self.ctx.org_id,
                            t.c.snapshot_id == self.snapshot_id,
                            t.c.id == evidence_id,
                        )
                        .limit(1)
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            return None
        return EvidenceView(
            evidence_id=row["id"],
            provider=f"{row['provider_name']} {row['provider_version']}",
            operation=row["operation"],
            basis=row["basis"],
            coverage=row["coverage_status"],
            limitations=tuple(str(x) for x in (row["limitations"] or [])),
            path=row["path"],
            start_line=row["start_line"],
            end_line=row["end_line"],
        )
