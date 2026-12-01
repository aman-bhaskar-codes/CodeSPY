# ruff: noqa: E501
"""Reading and saving a person's workbench settings and keybindings (VSC-10).

Personal to the signed-in person, so there is no organisation or repository to scope by: the person comes from the
session, never from the request. A save names the revision it was based on; a different current revision is a 409 that
carries the stored text, so the editor can merge or overwrite knowingly.
"""

from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from app.contracts.preferences import (
    PreferenceKind,
    PreferencePutV1,
    PreferenceRefused,
    PreferenceV1,
    validate_preference,
)
from app.db.transaction import transaction
from app.models.agent_tables import user_preferences as prefs
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

KINDS: tuple[PreferenceKind, ...] = ("settings", "keybindings")


async def _current(s: AsyncSession, user: UUID, kind: PreferenceKind) -> tuple[str, int]:
    row = (
        await s.execute(
            select(prefs.c.content, prefs.c.revision).where(
                prefs.c.principal_id == user, prefs.c.kind == kind
            )
        )
    ).one_or_none()
    return (row.content, row.revision) if row else ("", 0)


def register_preferences_routes(
    app: FastAPI,
    *,
    factory: async_sessionmaker[AsyncSession],
    principal: Callable[[Request], Awaitable[UUID]],
    json_body: Callable[..., Awaitable[Any]],
) -> None:
    def read_route(kind: PreferenceKind) -> None:
        @app.get(f"/api/v1/me/{kind}", name=f"read_my_{kind}")
        async def read(request: Request) -> PreferenceV1:
            user = await principal(request)
            async with transaction(factory) as s:
                content, revision = await _current(s, user, kind)
            return PreferenceV1(kind=kind, content=content, revision=revision)

    def write_route(kind: PreferenceKind) -> None:
        @app.put(f"/api/v1/me/{kind}", name=f"save_my_{kind}")
        async def write(request: Request) -> Any:
            user = await principal(request)
            body = await json_body(request, PreferencePutV1, 80 * 1024)
            try:
                validate_preference(kind, body.content)
            except PreferenceRefused as refusal:
                raise HTTPException(422, detail=str(refusal)) from None
            async with transaction(factory) as s:
                existing = (
                    await s.execute(
                        select(prefs.c.content, prefs.c.revision)
                        .where(prefs.c.principal_id == user, prefs.c.kind == kind)
                        .with_for_update()
                    )
                ).one_or_none()
                current = existing.revision if existing else 0
                saved = current == body.base_revision
                if saved and existing is None:
                    # Two first saves can race past the check; the primary key lets exactly one in.
                    inserted = await s.execute(
                        insert(prefs)
                        .values(principal_id=user, kind=kind, content=body.content, revision=1)
                        .on_conflict_do_nothing()
                    )
                    saved = bool(inserted.rowcount)  # type: ignore[attr-defined]
                    next_revision = 1
                elif saved:
                    next_revision = current + 1
                    await s.execute(
                        update(prefs)
                        .where(prefs.c.principal_id == user, prefs.c.kind == kind)
                        .values(content=body.content, revision=next_revision)
                    )
                if not saved:
                    content, revision = await _current(s, user, kind)
                    return JSONResponse(
                        status_code=409,
                        content={
                            "code": "preferences_conflict",
                            "kind": kind,
                            "content": content,
                            "revision": revision,
                        },
                    )
            return PreferenceV1(kind=kind, content=body.content, revision=next_revision)

    for kind in KINDS:
        read_route(kind)
        write_route(kind)
