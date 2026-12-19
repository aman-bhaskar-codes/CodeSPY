"""What a person can tell a session: message, approve, interrupt, cancel, change mode.

Each command is checked against who owns the session and what state it is in, recorded as an event
in the same transaction as its effect, and then the loop is scheduled to continue. The loop itself
never waits for a person: these commands are how a parked session wakes.
"""

import hashlib
from collections.abc import Awaitable, Callable, Sequence
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.contracts.agent_events import AgentEventV1
from app.db.transaction import transaction
from app.domain.errors import InvalidTransition, KillSwitchEngaged, ScopeViolation
from app.domain.scope import TenantContext
from app.models.agent_tables import agent_events, agent_sessions
from app.ports.sandbox import CheckpointUnknown
from app.services.agent.approvals import ApprovalRow, ApprovalService
from app.services.agent.audit import AuditLog, KillSwitch
from app.services.agent.checkpoints import CheckpointService, hidden
from app.services.agent.control import (
    FINISHED,
    SessionControl,
    SessionRow,
    finish_cancelled_session,
)
from app.services.agent.event_log import AgentEventLog
from app.services.agent.limits import LimitService
from app.services.agent.tools.ports import BaseFilesPort
from app.services.agent.wakeups import record_wakeup
from app.services.workspace.service import OpenWorkspace, WorkspaceService

Scheduler = Callable[[TenantContext, UUID], Awaitable[None]]
ACCEPTS_MESSAGES = frozenset({"idle", "interrupted"})


class AgentCommands:
    def __init__(
        self,
        factory: async_sessionmaker[AsyncSession],
        log: AgentEventLog,
        control: SessionControl,
        approvals: ApprovalService,
        schedule: Scheduler | None,
        *,
        workspaces: WorkspaceService,
        checkpoints: CheckpointService,
        audit: AuditLog | None = None,
        kill: KillSwitch | None = None,
        limits: LimitService | None = None,
        base_files: Callable[[SessionRow], Awaitable[BaseFilesPort | None]] | None = None,
    ) -> None:
        self.factory, self.log, self.control = factory, log, control
        self.approvals, self.schedule = approvals, schedule
        self.workspaces, self.checkpoints = workspaces, checkpoints
        self.audit, self.kill, self.limits, self.base_files = audit, kill, limits, base_files

    async def _own(self, ctx: TenantContext, session_id: UUID) -> SessionRow:
        row = await self.control.load(ctx.org_id, session_id)
        if row.principal_id != ctx.principal_id:
            raise ScopeViolation("agent session unavailable")
        return row

    async def open_workspace(self, ctx: TenantContext, session_id: UUID) -> OpenWorkspace:
        row = await self._own(ctx, session_id)
        if row.status in FINISHED:
            raise InvalidTransition("this session has ended")
        return await self.workspaces.open(ctx, session_id, row.repository_id, row.snapshot_id)

    async def send_message(
        self,
        ctx: TenantContext,
        session_id: UUID,
        text: str,
        context: list[dict[str, Any]] | None = None,
        *,
        request_key: str,
    ) -> AgentEventV1:
        """Start a turn. Sending the same request key again returns the same message."""
        row = await self._own(ctx, session_id)
        kill = self.kill
        if kill is not None and (why := await kill.reason(ctx.org_id)) is not None:
            raise KillSwitchEngaged(why)
        limits = self.limits
        if limits is not None:
            await limits.take(ctx.org_id, ctx.principal_id, "message", limits.limits.message)
            await limits.check_running(ctx.org_id, ctx.principal_id, session_id)
            await limits.check_spend(ctx.org_id)
        message_id = "u" + hashlib.sha256(f"{session_id}:{request_key}".encode()).hexdigest()[:16]
        async with transaction(self.factory) as s:
            known = await s.scalar(
                select(agent_events.c.seq).where(
                    agent_events.c.org_id == ctx.org_id,
                    agent_events.c.session_id == session_id,
                    agent_events.c.event_key == f"message.user.{message_id}",
                )
            )
        if known is None:
            if row.status in FINISHED:
                raise InvalidTransition("this session has ended")
            if row.status not in ACCEPTS_MESSAGES:
                raise InvalidTransition("the agent is working or waiting for an answer")
        turn = len(await self._user_messages(ctx, session_id)) + (0 if known else 1)
        async with transaction(self.factory) as s:
            event = await self.log.append(
                s,
                ctx.org_id,
                session_id,
                "message.user",
                {"message_id": message_id, "text": text, "context": context or []},
                turn=turn,
                event_key=f"message.user.{message_id}",
            )
            if known is None and self.schedule is None:
                await record_wakeup(s, ctx.org_id, session_id, event.seq)
        if known is None and self.schedule is not None:
            await self.schedule(ctx, session_id)
        return event

    async def _user_messages(self, ctx: TenantContext, session_id: UUID) -> list[AgentEventV1]:
        out: list[AgentEventV1] = []
        after = 0
        async with transaction(self.factory) as s:
            while True:
                page = await self.log.read_after(s, ctx.org_id, session_id, after, 200)
                out.extend(e for e in page if e.type == "message.user")
                if len(page) < 200:
                    return out
                after = page[-1].seq

    async def resolve_approval(
        self,
        ctx: TenantContext,
        session_id: UUID,
        approval_id: str,
        decision: str,
        *,
        scope: str = "once",
        rule: str | None = None,
        hunks: Sequence[str] | None = None,
    ) -> ApprovalRow:
        await self._own(ctx, session_id)
        row = await self.approvals.resolve(
            ctx.org_id,
            session_id,
            approval_id,
            decision=decision,
            by=ctx.principal_id,
            scope=scope,
            rule=rule,
            hunks=hunks,
            durable_wake=self.schedule is None,
        )
        if self.schedule is not None:
            await self.schedule(ctx, session_id)
        return row

    async def decide_patch(
        self,
        ctx: TenantContext,
        session_id: UUID,
        patch_id: str,
        decision: str,
        hunks: Sequence[str] | None = None,
    ) -> ApprovalRow:
        """Answer the approval of a patch: apply all of it, apply the chosen hunks, or reject it."""
        await self._own(ctx, session_id)
        pending = [
            a
            for a in await self.approvals.pending(ctx.org_id, session_id)
            if a.subject_kind == "patch" and a.subject_ref == patch_id
        ]
        if not pending:
            raise InvalidTransition("no approval is waiting for that patch")
        return await self.resolve_approval(
            ctx,
            session_id,
            pending[0].approval_id,
            "approved" if decision == "apply" else "rejected",
            hunks=hunks if decision == "apply" else None,
        )

    async def interrupt(self, ctx: TenantContext, session_id: UUID) -> None:
        """Stop after the current step. A session waiting on a person simply pauses."""
        row = await self._own(ctx, session_id)
        if row.status in FINISHED:
            raise InvalidTransition("this session has ended")
        await self.control.request(ctx.org_id, session_id, "interrupt")
        if await self.control.acquire(ctx.org_id, session_id):  # nobody is running it
            try:
                await self.control.clear_interrupt(ctx.org_id, session_id)
                await self.control.set_status(
                    ctx.org_id, session_id, "interrupted", reason="interrupted by the user"
                )
            finally:
                await self.control.release(ctx.org_id, session_id)

    async def cancel(self, ctx: TenantContext, session_id: UUID) -> None:
        await self._own(ctx, session_id)
        org = ctx.org_id
        control = SessionControl(self.factory, self.log, f"cancel-{uuid4().hex}")
        await control.request(org, session_id, "cancel")
        if not await control.acquire(org, session_id):
            return
        try:
            row = await control.load(org, session_id)
            await finish_cancelled_session(control, self.workspaces, ctx, row)
        finally:
            await control.release(org, session_id)

    async def set_mode(self, ctx: TenantContext, session_id: UUID, mode: str) -> None:
        row = await self._own(ctx, session_id)
        if row.status not in ACCEPTS_MESSAGES:
            raise InvalidTransition("the mode changes only between turns")
        if mode == row.mode:
            return
        async with transaction(self.factory) as s:
            await s.execute(
                update(agent_sessions)
                .where(agent_sessions.c.org_id == ctx.org_id, agent_sessions.c.id == session_id)
                .values(mode=mode)
            )
            await self.log.append(
                s, ctx.org_id, session_id, "session.mode.changed", {"mode": mode, "by": "user"}
            )

    async def set_take_over(self, ctx: TenantContext, session_id: UUID, enabled: bool) -> None:
        """Hand the session to the agent ("Agent drives") or take it back. Only between turns."""
        row = await self._own(ctx, session_id)
        if row.status not in ACCEPTS_MESSAGES:
            raise InvalidTransition("the agent is handed the session only between turns")
        if (row.limits.get("take_over") is True) == enabled:
            return
        async with transaction(self.factory) as s:
            await s.execute(
                update(agent_sessions)
                .where(agent_sessions.c.org_id == ctx.org_id, agent_sessions.c.id == session_id)
                .values(limits_json={**row.limits, "take_over": enabled})
            )
            if self.audit is not None:
                await self.audit.append(
                    s,
                    ctx.org_id,
                    "take_over.changed",
                    str(session_id),
                    {"enabled": enabled},
                    session_id=session_id,
                    principal_id=ctx.principal_id,
                )

    async def restore_checkpoint(
        self, ctx: TenantContext, session_id: UUID, checkpoint_id: str, scope: str
    ) -> None:
        """Take the workspace, the conversation or both back to a checkpoint.

        Only between turns (idle or interrupted) and only while no loop holds the session's lease;
        the restore holds it for its own duration, so a loop cannot start halfway. An unknown id is
        not found. Files: the sandbox goes back to the checkpoint and the difference is recorded as
        a user revision. Conversation: a ``checkpoint.restored`` event hides everything after the
        checkpoint from the model (see ``checkpoints``). Every restore appends its own event, so
        restoring again, or an older checkpoint after a newer one, simply rewinds again. A
        checkpoint made inside a span an earlier restore hid cannot restore the conversation.
        """
        row = await self._own(ctx, session_id)
        org = ctx.org_id
        checkpoints = self.checkpoints
        stored = await checkpoints.get(org, session_id, checkpoint_id)
        if row.status not in ACCEPTS_MESSAGES:
            raise InvalidTransition("a checkpoint is restored between turns")
        if not await self.control.acquire(org, session_id):
            raise InvalidTransition("the agent is working on this session")
        try:
            row = await self.control.load(org, session_id)
            if row.status not in ACCEPTS_MESSAGES:
                raise InvalidTransition("a checkpoint is restored between turns")
            if scope != "files":
                async with transaction(self.factory) as s:
                    events = await self.log.read_all(s, org, session_id)
                ranges = await checkpoints.hidden_ranges(org, session_id, events)
                if hidden(stored.boundary_seq, ranges):
                    raise InvalidTransition("that part of the conversation was restored away")
            if scope != "conversation":
                workspaces = self.workspaces
                workspace = await workspaces.open(
                    ctx, session_id, row.repository_id, row.snapshot_id
                )
                try:
                    await workspaces.restore(workspace, stored.ref)
                except CheckpointUnknown:
                    raise InvalidTransition("the checkpoint is no longer in the sandbox") from None
            async with transaction(self.factory) as s:
                await self.log.append(
                    s,
                    org,
                    session_id,
                    "checkpoint.restored",
                    {"checkpoint_id": checkpoint_id, "restore": scope},
                )
        finally:
            await self.control.release(org, session_id)
