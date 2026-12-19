"""Fence agent-run database writes against the current session lease."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.transaction import transaction
from app.models.agent_tables import agent_sessions


class AgentLeaseLost(Exception):  # noqa: N818 -- control flow
    """This run no longer owns a live lease."""


@dataclass(frozen=True)
class AgentRunLease:
    org_id: UUID
    session_id: UUID
    owner: str


run_lease: ContextVar[AgentRunLease | None] = ContextVar("agent_run_lease", default=None)


async def fence_agent_write(s: AsyncSession, org: UUID, session: UUID) -> None:
    lease = run_lease.get()
    if lease is None:
        return
    if (org, session) != (lease.org_id, lease.session_id):
        raise AgentLeaseLost

    # Keep the lease row locked through the caller's write and commit.
    active = await s.scalar(
        select(agent_sessions.c.id)
        .where(
            agent_sessions.c.org_id == org,
            agent_sessions.c.id == session,
            agent_sessions.c.lease_owner == lease.owner,
            agent_sessions.c.lease_until > func.clock_timestamp(),
        )
        .with_for_update()
    )
    if active is None:
        raise AgentLeaseLost


@asynccontextmanager
async def fence_workspace_edit(
    factory: async_sessionmaker[AsyncSession], org: UUID, session: UUID
) -> AsyncIterator[None]:
    """Keep the run's lease locked while the sandbox applies a patch."""
    if run_lease.get() is None:
        yield
        return
    async with transaction(factory) as s:
        await fence_agent_write(s, org, session)
        yield
