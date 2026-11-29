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
from app.logging_safe import describe
from app.models.agent_tables import agent_sessions, agent_spend_reservations
from app.services.agent.journal import AgentJournal
from app.services.agent.limits import LimitService, ModelMeter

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
        limits: LimitService | None = None,
        journal: AgentJournal | None = None,
    ) -> None:
        self.factory = factory
        self.retention = retention or AgentRetention()
        self.limits = limits
        self.journal = journal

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

    async def sweep_reservations(
        self, now: datetime | None = None, older_than_hours: int = 1
    ) -> int:
        """Close spend reservations left open over an hour: settle those with a receipt,
        release the rest (the call never finished). Returns how many were closed."""
        if self.limits is None or self.journal is None:
            return 0
        cutoff = (now or datetime.now(UTC)) - timedelta(hours=older_than_hours)
        table = agent_spend_reservations
        async with transaction(self.factory) as s:
            rows = (
                await s.execute(
                    select(table.c.org_id, table.c.session_id, table.c.effect_id)
                    .where(table.c.state == "reserved", table.c.created_at < cutoff)
                    .limit(BATCH)
                )
            ).all()
        for org, session, effect in rows:
            receipt = await self.journal.get(org, session, effect, "receipt")
            if receipt is not None:
                usage = receipt["usage"]
                await self.limits.settle(
                    org,
                    session,
                    effect,
                    int(usage["cost_micros"]),
                    meter=ModelMeter(
                        input_tokens=int(usage["input_tokens"]),
                        output_tokens=int(usage["output_tokens"]),
                        cache_read_tokens=int(usage["cache_read_tokens"]),
                        cache_write_tokens=int(usage["cache_write_tokens"]),
                        model_id=receipt.get("model_id"),
                    ),
                )
            else:
                await self.limits.release(org, session, effect)
        return len(rows)

    async def run_once(self, now: datetime | None = None) -> int:
        """Purge what is due in every organisation; returns how many sessions were removed."""
        await self.sweep_reservations(now)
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
            except Exception as error:
                logger.error("retention run failed: %s", describe(error))
            await asyncio.sleep(every_seconds)
