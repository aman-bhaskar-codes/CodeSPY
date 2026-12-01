"""Administrators' routes for the agent: the audit trail and the organisation's kill switch.

Only an organisation's owners and admins may use them; anyone else gets the same 404 as for an
organisation that does not exist.
"""

from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from app.contracts.agent_session import AgentKillSwitchRequestV1
from app.db.transaction import transaction
from app.models.tables import memberships
from app.security.capabilities import Capability, can
from app.services.agent.audit import AuditLog, KillSwitch
from fastapi import FastAPI, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


def register_agent_admin_routes(
    app: FastAPI,
    *,
    factory: async_sessionmaker[AsyncSession],
    principal: Callable[[Request], Awaitable[UUID]],
    json_body: Callable[..., Awaitable[Any]],
    audit: AuditLog,
    kill: KillSwitch,
    on_engaged: Callable[[UUID], Awaitable[None]] | None = None,
) -> None:
    async def admin(request: Request, org_id: UUID, capability: Capability) -> UUID:
        user = await principal(request)
        async with transaction(factory) as s:
            role = await s.scalar(
                select(memberships.c.role).where(
                    memberships.c.org_id == org_id, memberships.c.principal_id == user
                )
            )
        if role is None or not can(role, capability):
            raise HTTPException(404)
        return user

    @app.get("/api/v1/orgs/{org_id}/agent-audit")
    async def read_audit(
        request: Request, org_id: UUID, after: int = 0, limit: int = 100
    ) -> dict[str, Any]:
        if after < 0 or not 1 <= limit <= 500:
            raise HTTPException(422)
        await admin(request, org_id, Capability.ORG_AUDIT_READ)
        async with transaction(factory) as s:
            entries = await audit.read(s, org_id, after, limit)
        return {
            "items": [
                {
                    "seq": e.seq,
                    "kind": e.kind,
                    "subject": e.subject,
                    "detail": e.detail,
                    "session_id": str(e.session_id) if e.session_id else None,
                    "principal_id": str(e.principal_id) if e.principal_id else None,
                    "at": e.at.isoformat(),
                    "event_hash": e.event_hash,
                }
                for e in entries
            ]
        }

    @app.get("/api/v1/orgs/{org_id}/agent-audit/verify")
    async def verify_audit(request: Request, org_id: UUID) -> dict[str, Any]:
        await admin(request, org_id, Capability.ORG_AUDIT_READ)
        result = await audit.verify(factory, org_id)
        return {"ok": result.ok, "checked": result.checked, "broken_at": result.broken_at}

    @app.get("/api/v1/orgs/{org_id}/agent-kill-switch")
    async def read_kill_switch(request: Request, org_id: UUID) -> dict[str, Any]:
        await admin(request, org_id, Capability.ORG_KILL_SWITCH)
        reason = await kill.reason(org_id)
        return {"engaged": reason is not None, "reason": reason or ""}

    @app.put("/api/v1/orgs/{org_id}/agent-kill-switch")
    async def set_kill_switch(request: Request, org_id: UUID) -> dict[str, Any]:
        body = await json_body(request, AgentKillSwitchRequestV1)
        user = await admin(request, org_id, Capability.ORG_KILL_SWITCH)
        async with transaction(factory) as s:
            await kill.set(s, org_id, body.engaged, body.reason, user, audit)
        if body.engaged and on_engaged is not None:
            await on_engaged(org_id)  # running machines stop now, not at the next step
        return {"engaged": body.engaged, "reason": body.reason}
