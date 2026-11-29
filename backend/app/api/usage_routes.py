"""Reading the usage ledger (BIZ-0).

An organisation's owners and admins see the organisation's usage; each person sees their own across
the organisations they belong to. Ranges are at most 92 days.
"""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from app.contracts.usage import GroupBy, UsageGroupV1, UsageSummaryV1
from app.db.transaction import transaction
from app.models.agent_tables import usage_events as u
from app.models.tables import memberships
from app.security.capabilities import Capability, can
from fastapi import FastAPI, HTTPException, Request
from sqlalchemy import Select, cast, func, select
from sqlalchemy.dialects.postgresql import TEXT
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

MAX_DAYS = 92


def _range(start: datetime | None, end: datetime | None) -> tuple[datetime, datetime]:
    stop = end or datetime.now(UTC)
    first = start or stop - timedelta(days=30)
    if first.tzinfo is None or stop.tzinfo is None:
        raise HTTPException(422, "times need a time zone")
    if first >= stop or stop - first > timedelta(days=MAX_DAYS):
        raise HTTPException(422, f"the range must be positive and at most {MAX_DAYS} days")
    return first, stop


def _key(group_by: GroupBy):  # type: ignore[no-untyped-def]
    if group_by == "day":
        return cast(func.date_trunc("day", u.c.occurred_at), TEXT)
    if group_by == "meter":
        return u.c.meter
    if group_by == "principal":
        return func.coalesce(cast(u.c.principal_id, TEXT), "system")
    return func.coalesce(cast(u.c.session_id, TEXT), "none")


async def _summary(
    s: AsyncSession,
    where: list[Any],
    first: datetime,
    stop: datetime,
    group_by: GroupBy,
) -> UsageSummaryV1:
    key = _key(group_by).label("k")
    query: Select = (  # type: ignore[type-arg]
        select(
            key,
            u.c.meter,
            func.sum(u.c.quantity).label("q"),
            func.sum(u.c.cost_micros).label("c"),
            func.count().label("n"),
        )
        .where(*where, u.c.occurred_at >= first, u.c.occurred_at < stop)
        .group_by(key, u.c.meter)
        .order_by(key, u.c.meter)
    )
    rows = (await s.execute(query)).all()
    groups = [
        UsageGroupV1(
            key=str(r.k), meter=r.meter, quantity=int(r.q), cost_micros=int(r.c), events=r.n
        )
        for r in rows
    ]
    return UsageSummaryV1(
        start=first,
        end=stop,
        group_by=group_by,
        total_cost_micros=sum(g.cost_micros for g in groups),
        groups=groups,
    )


def register_usage_routes(
    app: FastAPI,
    *,
    factory: async_sessionmaker[AsyncSession],
    principal: Callable[[Request], Awaitable[UUID]],
) -> None:
    @app.get("/api/v1/orgs/{org_id}/usage")
    async def org_usage(
        request: Request,
        org_id: UUID,
        group_by: GroupBy = "day",
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> UsageSummaryV1:
        user = await principal(request)
        async with transaction(factory) as s:
            role = await s.scalar(
                select(memberships.c.role).where(
                    memberships.c.org_id == org_id, memberships.c.principal_id == user
                )
            )
            if role is None or not can(role, Capability.ORG_USAGE_READ):
                raise HTTPException(404)
            first, stop = _range(start, end)
            return await _summary(s, [u.c.org_id == org_id], first, stop, group_by)

    @app.get("/api/v1/me/usage")
    async def my_usage(
        request: Request,
        group_by: GroupBy = "day",
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> UsageSummaryV1:
        user = await principal(request)
        first, stop = _range(start, end)
        async with transaction(factory) as s:
            mine = select(memberships.c.org_id).where(memberships.c.principal_id == user)
            return await _summary(
                s, [u.c.principal_id == user, u.c.org_id.in_(mine)], first, stop, group_by
            )
