# ruff: noqa: E501
"""The workspace file system routes (VSC-2, section 9 of the VS Code parity plan).

All under ``/api/v1/agent-sessions/{session_id}/fs`` and scoped through the session's organisation like the other
session routes. Reads need the session; writes need the edit capability and carry the CSRF check of every write.
A write replayed with the same content is a no-op (``apply`` is idempotent), so the routes take no separate key.
"""

from collections.abc import Awaitable, Callable
from typing import Annotated, Any
from uuid import UUID, uuid4

from app.contracts.agent_fs import (
    MAX_FS_FILE_BYTES,
    FsDeleteV1,
    FsMkdirV1,
    FsMoveV1,
    FsRevisionV1,
)
from app.domain.scope import TenantContext
from app.models.agent_tables import agent_sessions
from app.services.agent.files import FileError, FileSaveConflict
from app.services.agent.fs import WorkspaceFs, WorkspaceSearch
from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse, Response

BASE = "/api/v1/agent-sessions/{session_id}/fs"
HASH = "[0-9a-f]{64}"


def _refused(status: int, code: str, **extra: Any) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={
            "schema_version": 1,
            "code": code,
            "message": code.replace("_", " "),
            "request_id": str(uuid4()),
            "retryable": False,
            **extra,
        },
    )


def _if_match(request: Request) -> str | None:
    raw = request.headers.get("if-match")
    if raw is None:
        return None
    value = raw.strip().removeprefix("W/").strip('"')
    return value if len(value) == 64 and all(c in "0123456789abcdef" for c in value) else ""


def register_fs_routes(
    app: FastAPI,
    fs: WorkspaceFs,
    *,
    resource_context: Callable[..., Awaitable[TenantContext]],
    json_body: Callable[..., Awaitable[Any]],
) -> None:
    async def run(coro: Awaitable[Any], *, hash_conflict_status: int = 409) -> Any:
        try:
            return await coro
        except FileError as e:
            return _refused(e.status, e.code)
        except FileSaveConflict as c:
            return _refused(
                hash_conflict_status,
                "workspace_conflict",
                path=c.path,
                expected_hash=c.expected,
                actual_hash=c.actual,
                author_of_actual=c.author,
            )

    @app.get(BASE + "/stat")
    async def fs_stat(request: Request, session_id: UUID, path: str) -> Any:
        ctx = await resource_context(request, agent_sessions, session_id)
        result = await run(fs.stat(ctx, session_id, path))
        return result if isinstance(result, JSONResponse) else result.model_dump(mode="json")

    @app.get(BASE + "/dir")
    async def fs_dir(
        request: Request, session_id: UUID, path: str, cursor: str | None = None
    ) -> Any:
        ctx = await resource_context(request, agent_sessions, session_id)
        result = await run(fs.listdir(ctx, session_id, path, cursor))
        return result if isinstance(result, JSONResponse) else result.model_dump(mode="json")

    @app.get(BASE + "/files")
    async def fs_paths(request: Request, session_id: UUID) -> Any:
        ctx = await resource_context(request, agent_sessions, session_id)
        result = await run(fs.paths(ctx, session_id))
        return result if isinstance(result, JSONResponse) else result.model_dump(mode="json")

    @app.get(BASE + "/changes")
    async def fs_changes(request: Request, session_id: UUID) -> Any:
        ctx = await resource_context(request, agent_sessions, session_id)
        result = await run(fs.changes(ctx, session_id))
        return result if isinstance(result, JSONResponse) else result.model_dump(mode="json")

    @app.get(BASE + "/base")
    async def fs_base(request: Request, session_id: UUID, path: str) -> Any:
        ctx = await resource_context(request, agent_sessions, session_id)
        result = await run(fs.base(ctx, session_id, path))
        if isinstance(result, JSONResponse):
            return result
        return Response(
            content=result.data,
            media_type="application/octet-stream",
            headers={
                "ETag": f'"{result.hash}"',
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Disposition": "attachment",
            },
        )

    search = WorkspaceSearch(fs.files)

    @app.get(BASE + "/search")
    async def fs_search(
        request: Request,
        session_id: UUID,
        q: str,
        regex: bool = False,
        case: bool = False,
        word: bool = False,
        include: Annotated[list[str] | None, Query(max_length=20)] = None,
        exclude: Annotated[list[str] | None, Query(max_length=20)] = None,
        limit: int = 500,
    ) -> Any:
        ctx = await resource_context(request, agent_sessions, session_id)
        result = await run(
            search.search(
                ctx,
                session_id,
                q,
                regex=regex,
                case=case,
                word=word,
                include=include or [],
                exclude=exclude or [],
                limit=limit,
            )
        )
        return result if isinstance(result, JSONResponse) else result.model_dump(mode="json")

    @app.get(BASE + "/file")
    async def fs_read(request: Request, session_id: UUID, path: str) -> Any:
        ctx = await resource_context(request, agent_sessions, session_id)
        result = await run(fs.read(ctx, session_id, path))
        if isinstance(result, JSONResponse):
            return result
        return Response(
            content=result.data,
            media_type="application/octet-stream",
            headers={
                "ETag": f'"{result.hash}"',
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Disposition": "attachment",
            },
        )

    @app.put(BASE + "/file")
    async def fs_write(
        request: Request,
        session_id: UUID,
        path: str,
        create: bool = False,
        overwrite: bool = False,
    ) -> Any:
        ctx = await resource_context(request, agent_sessions, session_id, write=True)
        declared = request.headers.get("content-length")
        if declared is not None and (not declared.isdigit() or int(declared) > MAX_FS_FILE_BYTES):
            return _refused(413, "file_too_large")
        match = _if_match(request)
        if match == "":
            return _refused(422, "if_match_invalid")
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > MAX_FS_FILE_BYTES:
                return _refused(413, "file_too_large")
        result = await run(
            fs.write(
                ctx,
                session_id,
                path,
                bytes(body),
                create=create,
                overwrite=overwrite,
                if_match=match,
            ),
            hash_conflict_status=412,
        )
        return result if isinstance(result, JSONResponse) else result.model_dump(mode="json")

    @app.post(BASE + "/mkdir")
    async def fs_mkdir(request: Request, session_id: UUID) -> Any:
        body = await json_body(request, FsMkdirV1, 16 * 1024)
        ctx = await resource_context(request, agent_sessions, session_id, write=True)
        result = await run(fs.mkdir(ctx, session_id, body.path))
        return (
            result
            if isinstance(result, JSONResponse)
            else FsRevisionV1(revision=result).model_dump()
        )

    @app.post(BASE + "/delete")
    async def fs_delete(request: Request, session_id: UUID) -> Any:
        body = await json_body(request, FsDeleteV1, 16 * 1024)
        ctx = await resource_context(request, agent_sessions, session_id, write=True)
        result = await run(fs.delete(ctx, session_id, body.path, body.recursive))
        return (
            result
            if isinstance(result, JSONResponse)
            else FsRevisionV1(revision=result).model_dump()
        )

    @app.post(BASE + "/rename")
    async def fs_rename(request: Request, session_id: UUID) -> Any:
        body = await json_body(request, FsMoveV1, 16 * 1024)
        ctx = await resource_context(request, agent_sessions, session_id, write=True)
        result = await run(fs.rename(ctx, session_id, body.source, body.to, body.overwrite))
        return (
            result
            if isinstance(result, JSONResponse)
            else FsRevisionV1(revision=result).model_dump()
        )

    @app.post(BASE + "/copy")
    async def fs_copy(request: Request, session_id: UUID) -> Any:
        body = await json_body(request, FsMoveV1, 16 * 1024)
        ctx = await resource_context(request, agent_sessions, session_id, write=True)
        result = await run(fs.copy(ctx, session_id, body.source, body.to, body.overwrite))
        return (
            result
            if isinstance(result, JSONResponse)
            else FsRevisionV1(revision=result).model_dump()
        )
