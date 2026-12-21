"""Record an agent wakeup in the transaction that appends its event."""

from uuid import UUID

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.agent_tables import agent_wakeups


async def record_wakeup(s: AsyncSession, org: UUID, session: UUID, event_seq: int) -> None:
    await s.execute(
        insert(agent_wakeups)
        .values(org_id=org, session_id=session, event_seq=event_seq)
        .on_conflict_do_nothing()
    )
