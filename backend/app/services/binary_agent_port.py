"""The agent's view of binary facts: one session's tenant, repository and snapshot, read once."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.contracts.binary_facts import BinaryFileFactsV1
from app.contracts.bundle_facts import BundleFactsV1
from app.db.transaction import transaction
from app.domain.scope import TenantContext
from app.services import binary_reads, bundle_reads


class BoundBinaryFacts:
    """Published facts never change, so they are read on first use and kept for the run."""

    def __init__(
        self,
        factory: async_sessionmaker[AsyncSession],
        ctx: TenantContext,
        repository_id: UUID,
        snapshot_id: UUID,
    ) -> None:
        self.factory, self.ctx = factory, ctx
        self.repository_id, self.snapshot_id = repository_id, snapshot_id
        self._files: list[BinaryFileFactsV1] | None = None
        self._bundles: list[BundleFactsV1] | None = None

    async def files(self) -> list[BinaryFileFactsV1]:
        if self._files is None:
            async with transaction(self.factory) as s:
                self._files = await binary_reads.facts(
                    s, self.ctx.org_id, self.ctx.principal_id, self.repository_id, self.snapshot_id
                )
        return self._files

    async def bundles(self) -> list[BundleFactsV1]:
        if self._bundles is None:
            async with transaction(self.factory) as s:
                self._bundles = await bundle_reads.facts(
                    s, self.ctx.org_id, self.ctx.principal_id, self.repository_id, self.snapshot_id
                )
        return self._bundles
