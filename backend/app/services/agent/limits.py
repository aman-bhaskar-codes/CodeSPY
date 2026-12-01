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
from app.models.agent_tables import agent_daily_spend, agent_sessions, agent_spend_reservations
from app.services.usage import UsageRecorder, UsageWho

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
    #: Prices for the estimate a call reserves (millionths of a dollar per token). Configuration, never taken
    #: from a model reply; the model adapter's own price table prices the settlement.
    input_micros_per_token: float = 0.30
    output_micros_per_token: float = 2.50


@dataclass(frozen=True)
class ModelMeter:
    """What the usage ledger records about a settled model call."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    model_id: str | None = None
    profile: str | None = None
    principal_id: UUID | None = None
    repository_id: UUID | None = None


class LimitService:
    def __init__(
        self,
        factory: async_sessionmaker[AsyncSession],
        limits: AgentLimits | None = None,
        usage: UsageRecorder | None = None,
    ) -> None:
        self.factory = factory
        self.limits = limits or AgentLimits()
        self.usage = usage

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

    # --- reservations: the cap is taken before a model call and settled after it -----------------------

    def estimate_micros(self, input_tokens: int, max_output_tokens: int) -> int:
        """The most a call can cost: the whole input plus every output token it may produce."""
        return math.ceil(
            max(0, input_tokens) * self.limits.input_micros_per_token
            + max(0, max_output_tokens) * self.limits.output_micros_per_token
        )

    async def reserve(
        self,
        org: UUID,
        session: UUID,
        effect_id: str,
        micros: int,
        session_cap_micros: int | None = None,
    ) -> bool:
        """Take ``micros`` of today's cap for one model call; False when the organisation's or the session's
        cap would be passed. Asking again for the same call is a replay and says yes without taking more."""
        day = datetime.now(UTC).date()
        async with transaction(self.factory) as s:
            # The organisation's day row is the lock: reservations of one organisation line up behind it.
            await s.execute(
                insert(agent_daily_spend)
                .values(org_id=org, day=day, cost_micros=0)
                .on_conflict_do_nothing(index_elements=["org_id", "day"])
            )
            spent = int(
                await s.scalar(
                    select(agent_daily_spend.c.cost_micros)
                    .where(agent_daily_spend.c.org_id == org, agent_daily_spend.c.day == day)
                    .with_for_update()
                )
                or 0
            )
            table = agent_spend_reservations
            key = (
                table.c.org_id == org,
                table.c.session_id == session,
                table.c.effect_id == effect_id,
            )
            existing = await s.scalar(select(table.c.state).where(*key))
            if existing in ("reserved", "settled"):
                return True
            open_total = int(
                await s.scalar(
                    select(func.coalesce(func.sum(table.c.reserved_micros), 0)).where(
                        table.c.org_id == org, table.c.state == "reserved"
                    )
                )
                or 0
            )
            if spent + open_total + micros > self.limits.daily_cost_micros:
                return False
            if session_cap_micros is not None:
                used = int(
                    await s.scalar(
                        select(
                            func.coalesce(
                                func.sum(
                                    func.coalesce(table.c.settled_micros, table.c.reserved_micros)
                                ),
                                0,
                            )
                        ).where(
                            table.c.org_id == org,
                            table.c.session_id == session,
                            table.c.state != "released",
                        )
                    )
                    or 0
                )
                if used + micros > session_cap_micros:
                    return False
            if existing == "released":  # a call that never started is being asked for again
                await s.execute(
                    table.update()
                    .where(*key)
                    .values(state="reserved", reserved_micros=micros, estimated=False)
                )
            else:
                await s.execute(
                    insert(table).values(
                        org_id=org, session_id=session, effect_id=effect_id, reserved_micros=micros
                    )
                )
            return True

    async def settle(
        self,
        org: UUID,
        session: UUID,
        effect_id: str,
        actual_micros: int,
        *,
        estimated: bool = False,
        meter: "ModelMeter | None" = None,
    ) -> bool:
        """Charge the real cost of a call once. True when this call settled it; False when it was already
        settled or released, or was never reserved (a receipt from before reservations existed)."""
        table = agent_spend_reservations
        async with transaction(self.factory) as s:
            moved = await s.scalar(
                table.update()
                .where(
                    table.c.org_id == org,
                    table.c.session_id == session,
                    table.c.effect_id == effect_id,
                    table.c.state == "reserved",
                )
                .values(
                    state="settled",
                    settled_micros=max(0, actual_micros),
                    estimated=estimated,
                    settled_at=text("clock_timestamp()"),
                )
                .returning(table.c.effect_id)
            )
            if moved is None:
                return False
            if meter is not None and self.usage is not None:
                await self.usage.record_model(
                    s,
                    UsageWho(org, meter.principal_id, meter.repository_id, session),
                    source="agent_model",
                    source_id=f"{session}:{effect_id}",
                    input_tokens=meter.input_tokens,
                    output_tokens=meter.output_tokens,
                    cache_read_tokens=meter.cache_read_tokens,
                    cache_write_tokens=meter.cache_write_tokens,
                    cost_micros=max(0, actual_micros),
                    model_id=meter.model_id,
                    profile=meter.profile,
                )
            if actual_micros > 0:
                await s.execute(
                    insert(agent_daily_spend)
                    .values(org_id=org, day=datetime.now(UTC).date(), cost_micros=actual_micros)
                    .on_conflict_do_update(
                        index_elements=["org_id", "day"],
                        set_={"cost_micros": agent_daily_spend.c.cost_micros + actual_micros},
                    )
                )
            return True

    async def release(self, org: UUID, session: UUID, effect_id: str) -> bool:
        """Give back a reservation for a call that never started."""
        table = agent_spend_reservations
        async with transaction(self.factory) as s:
            moved = await s.scalar(
                table.update()
                .where(
                    table.c.org_id == org,
                    table.c.session_id == session,
                    table.c.effect_id == effect_id,
                    table.c.state == "reserved",
                )
                .values(state="released", settled_at=text("clock_timestamp()"))
                .returning(table.c.effect_id)
            )
            return moved is not None
