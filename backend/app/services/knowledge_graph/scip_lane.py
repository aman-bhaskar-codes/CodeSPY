# ruff: noqa: E501
"""The precise-index lane after a facts analysis: index JavaScript and TypeScript, store the precise edges (KG-3).

It is best effort. The analysis is already published when this runs, so any failure here (no TypeScript, the indexer
failing or timing out, the principal's access having lapsed) leaves the heuristic graph exactly as it was and returns a short
reason. Only fixed reason strings are returned or logged, never repository text.
"""

import logging
from pathlib import Path
from typing import Protocol
from uuid import UUID

from app.analyzers.scip_import import ScipFormatError
from app.analyzers.scip_index import ScipRunError, selected
from app.analyzers.source import AdmittedSourceReader
from app.contracts.structure import SourceInputV1
from app.domain.errors import PersistenceError, ScopeViolation
from app.domain.scope import OrgRole, TenantContext
from app.logging_safe import describe
from app.services.knowledge_graph.service import KnowledgeGraphService, NoPublishedGraphError

log = logging.getLogger(__name__)


class ScipRunner(Protocol):
    async def index_scip(self, source: SourceInputV1, root: Path) -> bytes: ...


class ScipLane:
    def __init__(self, service: KnowledgeGraphService, runner: ScipRunner) -> None:
        self.service, self.runner = service, runner

    async def run(
        self,
        org_id: UUID,
        principal_id: UUID,
        repository_id: UUID,
        snapshot_id: UUID,
        source: SourceInputV1,
        root: Path,
    ) -> str:
        try:
            units = selected(AdmittedSourceReader(source, root).read_selected())
            if not units:
                return "no_typescript_sources"
            raw = await self.runner.index_scip(source, root)
            # The role is a placeholder: the service re-reads the principal's real authority on the snapshot's repository.
            ctx = TenantContext(org_id=org_id, principal_id=principal_id, role=OrgRole.MEMBER)
            stored = await self.service.import_scip(
                ctx, repository_id, snapshot_id, raw, {u.path: u.data for u in units}
            )
        except (
            PersistenceError,
            ScipFormatError,
            ScipRunError,
            ScopeViolation,
            NoPublishedGraphError,
            OSError,
        ) as error:
            log.warning("precise index not stored: %s", describe(error))
            return "not_stored"
        return f"stored_{stored}"
