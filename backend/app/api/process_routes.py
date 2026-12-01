# ruff: noqa: E501
"""The session's processes: list them and end one (DE-1). Needs the terminal capability, like the shell."""

from collections.abc import Awaitable, Callable
from typing import Any, Protocol
from uuid import UUID

from app.domain.errors import InvalidTransition, PersistenceError
from app.domain.scope import TenantContext
from app.models.agent_tables import agent_sessions
from app.ports.sandbox import SandboxError
from app.security.capabilities import Capability, require
from app.services.agent.processes import ProcessInfo
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse


class Processes(Protocol):
    async def list(self, ctx: TenantContext, session_id: UUID) -> list[ProcessInfo]: ...

    async def kill(self, ctx: TenantContext, session_id: UUID, pid: int) -> bool: ...


def register_process_routes(
    app: FastAPI,
    service: Processes,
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

    @app.get("/api/v1/agent-sessions/{session_id}/processes")
    async def list_processes(request: Request, session_id: UUID) -> dict[str, Any]:
        ctx = await context(request, session_id, write=False)
        try:
            rows = await service.list(ctx, session_id)
        except (InvalidTransition, SandboxError):
            raise HTTPException(409, "dev environment unavailable") from None
        return {
            "items": [
                {"pid": r.pid, "ppid": r.ppid, "name": r.name, "command": r.command} for r in rows
            ]
        }

    @app.post("/api/v1/agent-sessions/{session_id}/processes/{pid}/kill")
    async def kill_process(request: Request, session_id: UUID, pid: int) -> JSONResponse:
        ctx = await context(request, session_id, write=True)
        if pid <= 1:
            raise HTTPException(422, "pid must be above 1")
        try:
            killed = await service.kill(ctx, session_id, pid)
        except (InvalidTransition, SandboxError):
            raise HTTPException(409, "dev environment unavailable") from None
        return JSONResponse({"killed": killed})
