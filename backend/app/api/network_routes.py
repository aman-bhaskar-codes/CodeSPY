# ruff: noqa: E501
"""``GET`` and ``PUT /api/v1/agent-sessions/{id}/network``: the session's network mode (DE-5). The session's owner with the terminal capability only."""

from collections.abc import Awaitable, Callable
from typing import Protocol
from uuid import UUID

from app.domain.errors import InvalidTransition, PersistenceError
from app.domain.scope import TenantContext
from app.models.agent_tables import agent_sessions
from app.ports.sandbox import SandboxError
from app.security.capabilities import Capability, require
from app.services.agent.network import MODES, NetworkUnavailable
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict


class NetworkModeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: str


class Networks(Protocol):
    async def current(self, ctx: TenantContext, session_id: UUID) -> str: ...

    async def switch(self, ctx: TenantContext, session_id: UUID, mode: str) -> str: ...


def register_network_routes(
    app: FastAPI,
    service: Networks,
    *,
    resource_context: Callable[..., Awaitable[TenantContext]],
) -> None:
    async def context(request: Request, session_id: UUID, *, write: bool) -> TenantContext:
        try:
            ctx = await resource_context(request, agent_sessions, session_id, write=write)
            require(ctx, Capability.AGENT_TERMINAL)
        except (HTTPException, PersistenceError):
            raise HTTPException(404, "resource unavailable") from None
        return ctx

    @app.get("/api/v1/agent-sessions/{session_id}/network")
    async def read_network(request: Request, session_id: UUID) -> dict[str, object]:
        ctx = await context(request, session_id, write=False)
        try:
            return {"mode": await service.current(ctx, session_id), "modes": list(MODES)}
        except (InvalidTransition, NetworkUnavailable, SandboxError):
            raise HTTPException(409, "network modes are not available for this session") from None

    @app.put("/api/v1/agent-sessions/{session_id}/network")
    async def set_network(
        request: Request, session_id: UUID, body: NetworkModeRequest
    ) -> dict[str, object]:
        ctx = await context(request, session_id, write=True)
        if body.mode not in MODES:
            raise HTTPException(422, f"mode must be one of {', '.join(MODES)}")
        try:
            return {"mode": await service.switch(ctx, session_id, body.mode), "modes": list(MODES)}
        except (InvalidTransition, NetworkUnavailable, SandboxError):
            raise HTTPException(409, "network modes are not available for this session") from None
