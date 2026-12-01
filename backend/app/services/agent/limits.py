# ruff: noqa: E501
"""Rate limits for the agent: how fast a person may give commands, how many sessions run at once,
and how much an organisation may spend in a day.

A token bucket is one row per organisation, person and kind of command, and taking a token is one
statement in the database, so two requests cannot both take the last one and nothing is kept in
memory (it works with more than one API process). Every refusal says how long to wait.
"""

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.transaction import transaction
from app.domain.errors import RateLimited
from app.models.agent_tables import agent_daily_spend, agent_sessions

# One statement takes a token: the bucket refills for the time that has passed (up to its capacity),
# and the row is only changed when a whole token is there. No row returned means: not enough.
TAKE = text(
    "insert into agent_rate_buckets (org_id, principal_id, bucket, tokens) "
    "values (:o, :p, :b, cast(:cap as double precision) - cast(:cost as double precision)) "
    "on conflict (org_id, principal_id, bucket) do update "
    "set tokens = least(cast(:cap as double precision), agent_rate_buckets.tokens + extract(epoch from "
    "(clock_timestamp() - agent_rate_buckets.updated_at)) * cast(:rate as double precision)) - cast(:cost as double precision), "
    "updated_at = clock_timestamp() "
    "where least(cast(:cap as double precision), agent_rate_buckets.tokens + extract(epoch from "
    "(clock_timestamp() - agent_rate_buckets.updated_at)) * cast(:rate as double precision)) >= cast(:cost as double precision) "
    "returning tokens"
)
AVAILABLE = text(
    "select least(cast(:cap as double precision), tokens + extract(epoch from (clock_timestamp() - updated_at)) * cast(:rate as double precision)) "
    "from agent_rate_buckets where org_id = :o and principal_id = :p and bucket = :b"
)


@dataclass(frozen=True)
class Bucket:
    #: Most commands in a burst.
    capacity: float
    #: Tokens given back each second.
    per_second: float


@dataclass(frozen=True)
class AgentLimits:
    message: Bucket = Bucket(10, 10 / 60)  # ten a minute, in bursts of ten
    session: Bucket = Bucket(10, 10 / 3600)  # ten an hour
    terminal: Bucket = Bucket(10, 1 / 60)  # a new terminal a minute after the first ten
    running_sessions: int = 3  # per person, at one time
    daily_cost_micros: int = 50_000_000  # USD 50 per organisation per UTC day


class LimitService:
    def __init__(
        self,
        factory: async_sessionmaker[AsyncSession],
        limits: AgentLimits | None = None,
    ) -> None:
        self.factory = factory
        self.limits = limits or AgentLimits()

    async def take(
        self, org: UUID, principal: UUID, name: str, bucket: Bucket, cost: float = 1.0
    ) -> None:
        """Take ``cost`` from the person's bucket or raise ``RateLimited`` with the wait."""
        params = {
            "o": org,
            "p": principal,
            "b": name,
            "cap": bucket.capacity,
            "rate": bucket.per_second,
            "cost": cost,
        }
        async with transaction(self.factory) as s:
            taken = await s.scalar(TAKE, params)
            if taken is not None:
                return
            have = await s.scalar(AVAILABLE, params)
        wait = (cost - float(have or 0)) / bucket.per_second
        raise RateLimited(f"{name}_rate_limited", math.ceil(wait))

    async def check_running(
        self, org: UUID, principal: UUID, session_id: UUID | None = None
    ) -> None:
        """Refuse a new run while the person already has the most sessions working."""
        async with transaction(self.factory) as s:
            busy = await s.scalar(
                select(func.count())
                .select_from(agent_sessions)
                .where(
                    agent_sessions.c.org_id == org,
                    agent_sessions.c.principal_id == principal,
                    agent_sessions.c.status.in_(["running"]),
                    *([agent_sessions.c.id != session_id] if session_id else []),
                )
            )
        if (busy or 0) >= self.limits.running_sessions:
            raise RateLimited("too_many_running_sessions", 30)

    async def spent_today(self, org: UUID) -> int:
        async with transaction(self.factory) as s:
            return int(
                await s.scalar(
                    select(agent_daily_spend.c.cost_micros).where(
                        agent_daily_spend.c.org_id == org,
                        agent_daily_spend.c.day == datetime.now(UTC).date(),
                    )
                )
                or 0
            )

    async def add_spend(self, org: UUID, micros: int) -> None:
        if micros <= 0:
            return
        async with transaction(self.factory) as s:
            statement = insert(agent_daily_spend).values(
                org_id=org, day=datetime.now(UTC).date(), cost_micros=micros
            )
            await s.execute(
                statement.on_conflict_do_update(
                    index_elements=["org_id", "day"],
                    set_={"cost_micros": agent_daily_spend.c.cost_micros + micros},
                )
            )

    async def check_spend(self, org: UUID) -> None:
        if await self.spent_today(org) >= self.limits.daily_cost_micros:
            now = datetime.now(UTC)
            midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
            raise RateLimited("daily_cost_limit", int((midnight - now).total_seconds()))
