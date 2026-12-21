"""Consume durable agent wakeups from PostgreSQL in a local worker."""

import asyncio
from contextlib import suppress
from datetime import timedelta

from app.db.transaction import transaction
from app.domain.scope import OrgRole, TenantContext
from app.models.agent_tables import agent_sessions, agent_wakeups
from app.models.tables import memberships
from app.services.agent.runner import SessionRunner
from app.services.agent.workflow_shadow import WorkflowClassifier, observe_workflow
from sqlalchemy import and_, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


class AgentWorker:
    def __init__(
        self,
        factory: async_sessionmaker[AsyncSession],
        runner: SessionRunner,
        *,
        workflow_classifier: WorkflowClassifier | None = None,
    ) -> None:
        self.factory = factory
        self.runner = runner
        self.workflow_classifier = workflow_classifier

    async def tick(self) -> bool:
        """Handle one wakeup. A failed run or uncommitted acknowledgement can be retried."""
        wake = agent_wakeups
        earlier = wake.alias("earlier_agent_wakeup")
        query = (
            select(wake.c.org_id, wake.c.session_id, wake.c.event_seq)
            .where(
                wake.c.handled_at.is_(None),
                ~select(agent_sessions.c.id)
                .where(
                    agent_sessions.c.org_id == wake.c.org_id,
                    agent_sessions.c.id == wake.c.session_id,
                    agent_sessions.c.lease_until >= func.clock_timestamp(),
                )
                .exists(),
                ~select(earlier.c.event_seq)
                .where(
                    earlier.c.org_id == wake.c.org_id,
                    earlier.c.session_id == wake.c.session_id,
                    earlier.c.event_seq < wake.c.event_seq,
                    earlier.c.handled_at.is_(None),
                )
                .exists(),
            )
            .order_by(wake.c.created_at, wake.c.org_id, wake.c.session_id, wake.c.event_seq)
            .limit(1)
            .with_for_update(of=wake, skip_locked=True)
        )
        async with transaction(self.factory) as s:
            row = (await s.execute(query)).one_or_none()
            if row is None:
                return False

            # The delivery lock spans the run; the runner uses separate connections for its writes.
            await s.execute(text("SET LOCAL idle_in_transaction_session_timeout = 0"))
            owner = (
                await s.execute(
                    select(agent_sessions.c.principal_id, agent_sessions.c.mode, memberships.c.role)
                    .join(
                        memberships,
                        and_(
                            memberships.c.org_id == agent_sessions.c.org_id,
                            memberships.c.principal_id == agent_sessions.c.principal_id,
                        ),
                    )
                    .where(
                        agent_sessions.c.org_id == row.org_id, agent_sessions.c.id == row.session_id
                    )
                )
            ).one_or_none()
            if owner is not None and owner.role in ("owner", "admin", "member"):
                ctx = TenantContext(
                    org_id=row.org_id, principal_id=owner.principal_id, role=OrgRole(owner.role)
                )
                if self.workflow_classifier is not None:
                    [event] = await self.runner.d.log.read_after(
                        s, row.org_id, row.session_id, row.event_seq - 1, limit=1
                    )
                    if event.type == "message.user":
                        await observe_workflow(
                            self.workflow_classifier, event.payload["text"], owner.mode
                        )
                result = await self.runner.run(ctx, row.session_id)
                if result.kind in {"busy", "lease_lost"}:
                    return False
            await s.execute(
                update(wake)
                .where(
                    wake.c.org_id == row.org_id,
                    wake.c.session_id == row.session_id,
                    wake.c.event_seq == row.event_seq,
                )
                .values(handled_at=func.clock_timestamp())
            )
        return True

    async def recover_stalled(self, *, stale_after: timedelta = timedelta(minutes=5)) -> bool:
        """Reopen the last handled wakeup of one stalled durable session."""
        session = agent_sessions
        wake = agent_wakeups
        session_wakes = (
            select(wake.c.event_seq)
            .where(wake.c.org_id == session.c.org_id, wake.c.session_id == session.c.id)
            .correlate(session)
        )
        async with transaction(self.factory) as s:
            row = (
                await s.execute(
                    select(
                        session.c.org_id,
                        session.c.id,
                        session_wakes.order_by(wake.c.event_seq.desc())
                        .limit(1)
                        .scalar_subquery()
                        .label("event_seq"),
                    )
                    .where(
                        session.c.status == "running",
                        session.c.updated_at < func.clock_timestamp() - stale_after,
                        select(memberships.c.principal_id)
                        .where(
                            memberships.c.org_id == session.c.org_id,
                            memberships.c.principal_id == session.c.principal_id,
                            memberships.c.role.in_(("owner", "admin", "member")),
                        )
                        .exists(),
                        or_(
                            session.c.lease_until.is_(None),
                            session.c.lease_until < func.clock_timestamp(),
                        ),
                        session_wakes.exists(),
                        ~session_wakes.where(wake.c.handled_at.is_(None)).exists(),
                    )
                    .order_by(session.c.updated_at, session.c.org_id, session.c.id)
                    .limit(1)
                    .with_for_update(of=session, skip_locked=True)
                )
            ).one_or_none()
            if row is None:
                return False
            reopened = await s.scalar(
                update(wake)
                .where(
                    wake.c.org_id == row.org_id,
                    wake.c.session_id == row.id,
                    wake.c.event_seq == row.event_seq,
                    wake.c.handled_at.is_not(None),
                )
                .values(handled_at=None)
                .returning(wake.c.event_seq)
            )
        return reopened is not None

    async def serve(self, stop: asyncio.Event) -> None:
        loop = asyncio.get_running_loop()
        next_recovery = loop.time()
        while not stop.is_set():
            if loop.time() >= next_recovery:
                await self.recover_stalled()
                next_recovery = loop.time() + 30
            if not await self.tick():
                with suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), timeout=1)
