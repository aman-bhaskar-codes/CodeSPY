"""Deleting what has outlived its retention: finished agent sessions and everything they hold.

Sessions that ended (completed, failed or cancelled) are removed once they have not changed for
the retention period, with their events, journal, approvals, checkpoints and workspace records. A
session that is idle, running or waiting is never touched. The deletion is one database function
that only the worker and operator roles may run and that works on one organisation and a bounded
batch at a time (see migration 0057). The audit trail is kept.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.transaction import transaction
from app.models.agent_tables import agent_sessions

logger = logging.getLogger(__name__)

FINISHED = ("completed", "failed", "cancelled")
BATCH = 200


@dataclass(frozen=True)
class AgentRetention:
    #: How long an ended session is kept after its last change. Never less than two days.
    session_days: int = 30

    def __post_init__(self) -> None:
        if self.session_days < 2:
            raise ValueError("retention must be at least two days")


PURGE = text("select public.codespy_purge_agent_sessions(:org, :cutoff, :n)")


class RetentionService:
    def __init__(
        self,
        factory: async_sessionmaker[AsyncSession],
        retention: AgentRetention | None = None,
    ) -> None:
        self.factory = factory
        self.retention = retention or AgentRetention()

    def cutoff(self, now: datetime | None = None) -> datetime:
        return (now or datetime.now(UTC)) - timedelta(days=self.retention.session_days)

    async def organisations_due(self, cutoff: datetime, limit: int = 100) -> list[UUID]:
        async with transaction(self.factory) as s:
            rows = await s.execute(
                select(agent_sessions.c.org_id)
                .where(agent_sessions.c.status.in_(FINISHED), agent_sessions.c.updated_at < cutoff)
                .distinct()
                .limit(limit)
            )
            return list(rows.scalars())

    async def purge_organisation(self, org: UUID, cutoff: datetime) -> int:
        """Remove every expired finished session of one organisation, a batch at a time."""
        removed = 0
        while True:
            async with transaction(self.factory) as s:
                n = int(await s.scalar(PURGE, {"org": org, "cutoff": cutoff, "n": BATCH}) or 0)
            removed += n
            if n < BATCH:
                return removed

    async def run_once(self, now: datetime | None = None) -> int:
        """Purge what is due in every organisation; returns how many sessions were removed."""
        cutoff = self.cutoff(now)
        total = 0
        for org in await self.organisations_due(cutoff):
            total += await self.purge_organisation(org, cutoff)
        if total:
            logger.info("retention removed %d finished sessions", total)
        return total

    async def run_forever(self, every_seconds: float = 3600.0) -> None:
        """Run once an hour until cancelled. A failed run is logged and tried again next time."""
        import asyncio

        while True:
            try:
                await self.run_once()
            except Exception:
                logger.exception("retention run failed")
            await asyncio.sleep(every_seconds)
