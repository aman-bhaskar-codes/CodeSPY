"""Agent session lifecycle: create (idempotent), read, state and event pages."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any, Literal, cast
from uuid import UUID, uuid4

from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.contracts.agent_events import AgentEventV1
from app.contracts.agent_session import (
    DEFAULT_COST_MICROS_LIMIT,
    DEFAULT_MAX_STEPS,
    DEFAULT_MAX_TOOL_CALLS,
    AgentSessionCreateRequestV1,
    AgentSessionSummaryV1,
    AgentSessionV1,
    AgentSessionWaitingV1,
    AgentStateV1,
)
from app.db.transaction import transaction
from app.domain.canonical_json import semantic_digest
from app.domain.errors import DuplicateConflict, ScopeViolation
from app.domain.scope import TenantContext
from app.models.agent_tables import agent_approvals, agent_events, agent_sessions
from app.models.phase2_tables import PHASE2_TABLES
from app.models.tables import memberships
from app.services.agent.audit import AuditLog
from app.services.agent.event_log import READ_BATCH, AgentEventLog
from app.services.agent.limits import LimitService
from app.services.agent.state import reduce_events

MAX_PAGE = 500
Risk = Literal["low", "medium", "high"]
TITLE_CHARS = 60
LAST_MESSAGE_CHARS = 200
DEFAULT_TITLE = "New session"


def _view(row: Any) -> AgentSessionV1:
    created: datetime = row.created_at
    return AgentSessionV1(
        id=row.id,
        repository_id=row.repository_id,
        snapshot_id=row.base_snapshot_id,
        mode=row.mode,
        status=row.status,
        model_profile=row.model_profile,
        last_seq=int(row.last_seq),
        created_at=created.isoformat(),
        take_over=(row.limits_json or {}).get("take_over") is True,
    )


class AgentSessionService:
    def __init__(
        self,
        factory: async_sessionmaker[AsyncSession],
        log: AgentEventLog,
        audit: AuditLog | None = None,
        limits: LimitService | None = None,
    ) -> None:
        self.factory, self.log, self.audit, self.limits = factory, log, audit, limits

    async def create(
        self, ctx: TenantContext, request: AgentSessionCreateRequestV1, idempotency_key: str
    ) -> AgentSessionV1:
        digest = semantic_digest(request.model_dump(mode="json"))
        if self.limits is not None:
            await self.limits.take(
                ctx.org_id, ctx.principal_id, "session", self.limits.limits.session
            )
        async with transaction(self.factory) as s:
            existing = (
                await s.execute(
                    select(agent_sessions).where(
                        agent_sessions.c.org_id == ctx.org_id,
                        agent_sessions.c.principal_id == ctx.principal_id,
                        agent_sessions.c.idempotency_key == idempotency_key,
                    )
                )
            ).one_or_none()
            if existing is not None:
                if existing.request_digest != digest:
                    raise DuplicateConflict("idempotency key reused with a different request")
                return _view(existing)
            session_id = uuid4()
            limits = {
                "max_steps": DEFAULT_MAX_STEPS,
                "max_tool_calls": DEFAULT_MAX_TOOL_CALLS,
                "cost_micros_limit": DEFAULT_COST_MICROS_LIMIT,
            }
            await s.execute(
                insert(agent_sessions).values(
                    org_id=ctx.org_id,
                    id=session_id,
                    repository_id=request.repository_id,
                    base_snapshot_id=request.snapshot_id,
                    principal_id=ctx.principal_id,
                    mode=request.mode,
                    model_profile=request.model_profile,
                    limits_json=limits,
                    idempotency_key=idempotency_key,
                    request_digest=digest,
                )
            )
            await self.log.append(
                s,
                ctx.org_id,
                session_id,
                "session.created",
                {
                    "mode": request.mode,
                    "base_snapshot_id": str(request.snapshot_id),
                    "model_profile": request.model_profile,
                    "limits": limits,
                },
                event_key="session.created",
            )
            if self.audit is not None:
                await self.audit.append(
                    s,
                    ctx.org_id,
                    "session.created",
                    str(session_id),
                    {"mode": request.mode, "profile": request.model_profile},
                    session_id=session_id,
                    principal_id=ctx.principal_id,
                )
            return await self._get(s, ctx, session_id)

    async def get(self, ctx: TenantContext, session_id: UUID) -> AgentSessionV1:
        async with transaction(self.factory) as s:
            return await self._get(s, ctx, session_id)

    async def _get(self, s: AsyncSession, ctx: TenantContext, session_id: UUID) -> AgentSessionV1:
        row = (
            await s.execute(
                select(agent_sessions).where(
                    agent_sessions.c.org_id == ctx.org_id,
                    agent_sessions.c.id == session_id,
                    agent_sessions.c.principal_id == ctx.principal_id,
                )
            )
        ).one_or_none()
        if row is None:
            raise ScopeViolation("agent session unavailable")
        return _view(row)

    async def state(self, ctx: TenantContext, session_id: UUID) -> AgentStateV1:
        events: list[AgentEventV1] = []
        async with transaction(self.factory) as s:
            await self._get(s, ctx, session_id)
            after = 0
            while True:
                page = await self.log.read_after(s, ctx.org_id, session_id, after, READ_BATCH)
                events.extend(page)
                if len(page) < READ_BATCH:
                    break
                after = page[-1].seq
        return reduce_events(session_id, events)

    async def events(
        self, ctx: TenantContext, session_id: UUID, after: int, limit: int
    ) -> list[AgentEventV1]:
        async with transaction(self.factory) as s:
            await self._get(s, ctx, session_id)
            return await self.log.read_after(s, ctx.org_id, session_id, after, min(limit, MAX_PAGE))

    async def list_for_principal(
        self,
        principal_id: UUID,
        repository_id: UUID | None,
        limit: int,
        org_id: UUID | None = None,
    ) -> list[AgentSessionSummaryV1]:
        """The caller's own sessions, newest first, with first-message title and cost."""
        grants = PHASE2_TABLES["repository_grants"]
        query = (
            select(agent_sessions)
            .join(
                memberships,
                (memberships.c.org_id == agent_sessions.c.org_id)
                & (memberships.c.principal_id == agent_sessions.c.principal_id),
            )
            .join(
                grants,
                (grants.c.org_id == agent_sessions.c.org_id)
                & (grants.c.repository_id == agent_sessions.c.repository_id)
                & (grants.c.principal_id == agent_sessions.c.principal_id)
                & grants.c.revoked_at.is_(None),
            )
            .where(agent_sessions.c.principal_id == principal_id)
            .order_by(agent_sessions.c.updated_at.desc(), agent_sessions.c.id.desc())
            .limit(limit)
        )
        if org_id is not None:
            query = query.where(agent_sessions.c.org_id == org_id)
        if repository_id is not None:
            query = query.where(agent_sessions.c.repository_id == repository_id)
        async with transaction(self.factory) as s:
            sessions = (await s.execute(query)).all()
            ids = [r.id for r in sessions]
            orgs = {r.org_id for r in sessions}
            wanted: dict[UUID, set[int]] = {i: set() for i in ids}
            if ids:
                for event_type, fn in (
                    ("message.user", func.min),
                    ("session.limits", func.max),
                    ("message.completed", func.max),
                ):
                    seqs = (
                        await s.execute(
                            select(agent_events.c.session_id, fn(agent_events.c.seq))
                            .where(
                                agent_events.c.org_id.in_(orgs),
                                agent_events.c.session_id.in_(ids),
                                agent_events.c.type == event_type,
                            )
                            .group_by(agent_events.c.session_id)
                        )
                    ).all()
                    for session_id, seq in seqs:
                        wanted[session_id].add(int(seq))
            rows: Sequence[Any] = []
            pairs = [(i, q) for i, qs in wanted.items() for q in qs]
            if pairs:
                rows = (
                    await s.execute(
                        select(agent_events).where(
                            agent_events.c.org_id.in_(orgs),
                            agent_events.c.session_id.in_(ids),
                            agent_events.c.seq.in_({q for _, q in pairs}),
                            agent_events.c.type.in_(
                                ("message.user", "session.limits", "message.completed")
                            ),
                        )
                    )
                ).all()
        wanted_pairs = set(pairs)
        titles: dict[UUID, str] = {}
        costs: dict[UUID, int] = {}
        last: dict[UUID, str] = {}
        for row in rows:
            if (row.session_id, int(row.seq)) not in wanted_pairs:
                continue
            event = self.log._decode(row)
            if row.type == "message.user":
                titles[row.session_id] = str(event.payload.get("text", ""))[:TITLE_CHARS]
            elif row.type == "message.completed":
                last[row.session_id] = " ".join(str(event.payload.get("text", "")).split())[
                    :LAST_MESSAGE_CHARS
                ]
            else:
                costs[row.session_id] = int(event.payload.get("cost_micros_settled", 0))
        updated: dict[UUID, datetime] = {r.id: r.updated_at for r in sessions}
        waiting = await self._waiting([r for r in sessions if r.status == "waiting_approval"])
        return [
            AgentSessionSummaryV1(
                id=r.id,
                status=r.status,
                mode=r.mode,
                title=titles.get(r.id) or DEFAULT_TITLE,
                updated_at=updated[r.id].isoformat(),
                cost_micros_settled=costs.get(r.id, 0),
                repository_id=r.repository_id,
                snapshot_id=r.base_snapshot_id,
                last_message=last.get(r.id, ""),
                waiting=waiting.get(r.id),
            )
            for r in sessions
        ]

    async def _waiting(self, sessions: Sequence[Any]) -> dict[UUID, AgentSessionWaitingV1]:
        """What each session waiting for the person is waiting on (its oldest open request)."""
        out: dict[UUID, AgentSessionWaitingV1] = {}
        for r in sessions:
            async with transaction(self.factory) as s:
                approval = (
                    await s.execute(
                        select(agent_approvals)
                        .where(
                            agent_approvals.c.org_id == r.org_id,
                            agent_approvals.c.session_id == r.id,
                            agent_approvals.c.status == "pending",
                        )
                        .order_by(agent_approvals.c.requested_seq)
                        .limit(1)
                    )
                ).first()
                if approval is None:
                    continue
                proposed: Sequence[Any] = []
                if approval.subject_kind == "tool_call":
                    proposed = (
                        await s.execute(
                            select(agent_events)
                            .where(
                                agent_events.c.org_id == r.org_id,
                                agent_events.c.session_id == r.id,
                                agent_events.c.type == "tool.call.proposed",
                                agent_events.c.seq < approval.requested_seq,
                            )
                            .order_by(agent_events.c.seq.desc())
                            .limit(25)
                        )
                    ).all()
            title, detail, risk = _what_is_asked(approval, proposed, self.log)
            out[r.id] = AgentSessionWaitingV1(
                approval_id=approval.approval_id,
                kind=approval.subject_kind,
                title=title,
                detail=detail,
                risk=risk,
            )
        return out


def _what_is_asked(
    approval: Any, proposed: Sequence[Any], log: Any
) -> tuple[str, str, Risk | None]:
    """A title, a detail line and the risk for one open request."""
    kind = approval.subject_kind
    if kind == "patch":
        return "Review file changes", str(approval.reason)[:400], None
    if kind == "plan":
        return "Approve the plan", str(approval.reason)[:400], None
    if kind == "publish":
        return "Approve publishing", str(approval.reason)[:400], None
    for row in proposed:
        payload = log._decode(row).payload
        if payload.get("tool_call_id") == approval.subject_ref:
            tool = str(payload.get("tool", "a tool"))
            return (
                f"Allow {tool}",
                " ".join(str(payload.get("args_preview", "")).split())[:2048],
                cast(Risk, payload.get("risk", "low")),
            )
    return "Allow a tool call", str(approval.reason)[:400], "medium"
