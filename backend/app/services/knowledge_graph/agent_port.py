# ruff: noqa: E501
"""The agent's view of the knowledge graph: one session's tenant, repository and snapshot, bound once."""

from typing import Literal
from uuid import UUID

from app.contracts.knowledge_graph import KgBudgetV1, KgQueryV1, KgResultV1
from app.contracts.workspace import SandboxHandleV1
from app.db.transaction import transaction
from app.domain.errors import ScopeViolation
from app.domain.scope import TenantContext
from app.models.tables import evidence_records, source_files
from app.ports.sandbox import SandboxPort
from app.services.agent.tools.base import ToolContext
from app.services.agent.tools.git_tools import changes
from app.services.agent.tools.ports import BaseFilesPort, EvidenceView
from app.services.knowledge_graph import queries
from app.services.knowledge_graph.overlay import (
    Extractor,
    isolated_extractor,
    mark_stale,
    overlay_graph,
)
from app.services.knowledge_graph.projection import KgGraph
from app.services.knowledge_graph.service import BaseInputs, KnowledgeGraphService
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


class BoundGraph:
    """Queries for one session. The published graph never changes, so it is built once; the session's own edits
    are laid over it (``overlay.py``) each time the workspace has changed, so the graph describes the code as the
    agent has left it."""

    def __init__(
        self,
        factory: async_sessionmaker[AsyncSession],
        ctx: TenantContext,
        repository_id: UUID,
        snapshot_id: UUID,
        service: KnowledgeGraphService | None = None,
        extract: Extractor | None = None,
    ) -> None:
        self.factory = factory
        self.ctx, self.repository_id, self.snapshot_id = ctx, repository_id, snapshot_id
        self.service = service or KnowledgeGraphService(factory)
        self.extract = extract
        self._base: BaseInputs | None = None
        self._built: KgGraph | None = None
        self._tools: ToolContext | None = None
        self._overlay: tuple[tuple[tuple[str, str | None], ...], KgGraph] | None = None

    def with_workspace(
        self, sandbox: SandboxPort, handle: SandboxHandleV1, base: BaseFilesPort | None
    ) -> "BoundGraph":
        """Tell the graph where the session's files are, so edits show. Returns itself."""
        self._tools = ToolContext(sandbox=sandbox, handle=handle, base=base)
        return self

    async def _graph(self) -> tuple[KgGraph, Literal["structural", "facts"]]:
        if self._base is None:
            self._base = await self.service.inputs(self.ctx, self.repository_id, self.snapshot_id)
            self._built = self._base.build()
        base, built = self._base, self._built
        assert built is not None
        changed = await changes(self._tools) if self._tools is not None else None
        if not changed:
            return built, base.origin
        tools = self._tools
        assert tools is not None
        now = await tools.sandbox.file_hashes(tools.handle)
        signature = tuple((p, now.get(p)) for p in sorted(changed))
        if self._overlay is not None and self._overlay[0] == signature:
            return self._overlay[1], base.origin
        if base.origin == "structural":
            graph = mark_stale(
                built.model_copy() if hasattr(built, "model_copy") else built, changed
            )
        else:

            async def read(path: str) -> bytes | None:
                try:
                    return await tools.sandbox.read_bytes(tools.handle, path)
                except Exception:
                    return None

            graph, _ = await overlay_graph(
                base.run_id, base.entries, base.paths, base.manifests, changed, read,
                self.extract or isolated_extractor,
            )  # fmt: skip
        self._overlay = (signature, graph)
        return graph, base.origin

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
