# ruff: noqa: E501
"""The person's home folder in dev containers (DE-6): how full it is, empty it, download it (an account-page feature).

Only the person's own home is ever reachable: the folder is derived from the organisation in the path (they must be a member with the
terminal capability) and their own id, never from anything the caller names. Reset is refused while a container is using the home.
"""

import asyncio
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any, Protocol
from uuid import UUID

from app.db.transaction import transaction
from app.models.tables import memberships
from app.security.capabilities import Capability, can
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

CHUNK = 256 * 1024


class Homes(Protocol):
    quota: int

    def size(self, org: UUID, principal: UUID) -> int: ...
    def reset(self, org: UUID, principal: UUID) -> None: ...
    def write_zip(self, org: UUID, principal: UUID, out: Any) -> int: ...


def register_home_routes(
    app: FastAPI,
    *,
    factory: async_sessionmaker[AsyncSession],
    principal: Callable[[Request], Awaitable[UUID]],
    homes: Homes | None,
    in_use: Callable[[UUID, UUID], bool],
) -> None:
    async def member(request: Request, org_id: UUID) -> UUID:
        user = await principal(request)
        async with transaction(factory) as s:
            role = await s.scalar(
                select(memberships.c.role).where(
                    memberships.c.org_id == org_id, memberships.c.principal_id == user
                )
            )
        if role is None or not can(role, Capability.AGENT_TERMINAL) or homes is None:
            raise HTTPException(404)
        return user

    @app.get("/api/v1/orgs/{org_id}/me/home")
    async def home_status(request: Request, org_id: UUID) -> dict[str, Any]:
        user = await member(request, org_id)
        assert homes is not None
        size = await asyncio.to_thread(homes.size, org_id, user)
        return {"size_bytes": size, "quota_bytes": homes.quota, "over_quota": size > homes.quota}

    @app.post("/api/v1/orgs/{org_id}/me/home/reset")
    async def reset_home(request: Request, org_id: UUID) -> JSONResponse:
        user = await member(request, org_id)
        assert homes is not None
        if in_use(org_id, user):
            raise HTTPException(409, "a dev container is using the home; end its session first")
        await asyncio.to_thread(homes.reset, org_id, user)
        return JSONResponse({"reset": True})

    @app.get("/api/v1/orgs/{org_id}/me/home/download")
    async def download_home(request: Request, org_id: UUID) -> StreamingResponse:
        user = await member(request, org_id)
        assert homes is not None
        archive = tempfile.SpooledTemporaryFile(max_size=32 * 1024 * 1024)  # noqa: SIM115 - closed after the stream
        await asyncio.to_thread(homes.write_zip, org_id, user, archive)
        archive.seek(0)

        async def chunks() -> AsyncIterator[bytes]:
            try:
                while data := await asyncio.to_thread(archive.read, CHUNK):
                    yield data
            finally:
                archive.close()

        return StreamingResponse(
            chunks(),
            media_type="application/zip",
            headers={
                "Content-Disposition": 'attachment; filename="home.zip"',
                "Cache-Control": "no-store",
            },
        )
