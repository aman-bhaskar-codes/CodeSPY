"""Agent session routes (AEP/1, section 5): create, read, state, paged events and the SSE stream."""

import re
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any
from uuid import UUID, uuid4

from app.api.agent_admin_routes import register_agent_admin_routes
from app.api.agent_fs_routes import register_fs_routes
from app.api.gallery_routes import register_gallery_routes
from app.api.home_routes import register_home_routes
from app.api.network_routes import register_network_routes
from app.api.preferences_routes import register_preferences_routes
from app.api.preview_link_route import register_preview_link_route
from app.api.process_routes import register_process_routes
from app.api.remote_gateway import register_remote_gateway
from app.api.terminal_route import register_terminal_route
from app.api.usage_routes import register_usage_routes
from app.contracts.agent_session import (
    AgentApprovalDecisionV1,
    AgentFilePutV1,
    AgentFileSavedV1,
    AgentFileV1,
    AgentMessageRequestV1,
    AgentModeRequestV1,
    AgentPatchDecisionV1,
    AgentRestoreRequestV1,
    AgentSessionCreateRequestV1,
    AgentSessionListV1,
    AgentTakeOverRequestV1,
)
from app.db.transaction import transaction
from app.domain.scope import TenantContext
from app.models.agent_tables import agent_sessions
from app.ports.remote import NoRemoteTargets, RemoteTargets
from app.services.agent.commands import AgentCommands
from app.services.agent.event_log import AgentEventLog, Waiter, tail
from app.services.agent.files import FileError, FileSaveConflict, WorkspaceFiles
from app.services.agent.fs import WorkspaceFs
from app.services.agent.journal import AgentJournal
from app.services.agent.network import NetworkService
from app.services.agent.processes import ProcessService
from app.services.agent.sessions import AgentSessionService
from app.services.agent.terminal import TerminalService
from app.services.agent.workflow_shadow import select_workflow
from app.services.extensions.wiring import gallery_from_environment
from app.services.preview import PreviewLinks
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

STREAM_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


def _after(request: Request, query_after: int | None) -> int:
    header = request.headers.get("last-event-id")
    if header is not None:
        if not header.isdigit() or len(header) > 18:
            raise HTTPException(422)
        return int(header)
    if query_after is not None and query_after < 0:
        raise HTTPException(422)
    return query_after or 0


def register_agent_routes(
    app: FastAPI,
    *,
    factory: async_sessionmaker[AsyncSession],
    log: AgentEventLog,
    waiter: Waiter,
    repository_context: Callable[..., Awaitable[TenantContext]],
    resource_context: Callable[..., Awaitable[TenantContext]],
    json_body: Callable[..., Awaitable[Any]],
    idempotency_key: Callable[[Request], str],
    poll_seconds: float = 2.0,
    commands: AgentCommands | None = None,
    journal: AgentJournal | None = None,
    principal: Callable[[Request], Awaitable[UUID]] | None = None,
    origin: str | None = None,
    remote_targets: RemoteTargets | None = None,
    preview_links: PreviewLinks | None = None,
    blueprint_context: Callable[..., Awaitable[str]] | None = None,
) -> AgentSessionService:
    service = AgentSessionService(
        factory,
        log,
        audit=commands.audit if commands is not None else None,
        limits=commands.limits if commands is not None else None,
    )

    @app.post("/api/v1/agent-sessions", status_code=201)
    async def create_agent_session(request: Request) -> JSONResponse:
        body = await json_body(request, AgentSessionCreateRequestV1)
        ctx = await repository_context(request, body.repository_id, write=True)
        created = await service.create(ctx, body, idempotency_key(request))
        return JSONResponse(status_code=201, content=created.model_dump(mode="json"))

    @app.get("/api/v1/agent-sessions")
    async def list_agent_sessions(
        request: Request, repository_id: UUID | None = None, limit: int = 50
    ) -> dict[str, Any]:
        if not 1 <= limit <= 100:
            raise HTTPException(422)
        if repository_id is not None:
            ctx = await repository_context(request, repository_id)
            items = await service.list_for_principal(
                ctx.principal_id, repository_id, limit, org_id=ctx.org_id
            )
        else:
            if principal is None:
                raise HTTPException(404)
            items = await service.list_for_principal(await principal(request), None, limit)
        return AgentSessionListV1(items=tuple(items)).model_dump(mode="json")

    @app.get("/api/v1/agent-sessions/{session_id}")
    async def read_agent_session(request: Request, session_id: UUID) -> dict[str, Any]:
        ctx = await resource_context(request, agent_sessions, session_id)
        return (await service.get(ctx, session_id)).model_dump(mode="json")

    @app.get("/api/v1/agent-sessions/{session_id}/state")
    async def read_agent_state(request: Request, session_id: UUID) -> dict[str, Any]:
        ctx = await resource_context(request, agent_sessions, session_id)
        return (await service.state(ctx, session_id)).model_dump(mode="json")

    @app.get("/api/v1/agent-sessions/{session_id}/tool-calls/{call_id}/frames")
    async def read_tool_frames(request: Request, session_id: UUID, call_id: str) -> JSONResponse:
        """The pictures kept from a browser check, for the session's owner."""
        if journal is None or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", call_id):
            raise HTTPException(404)
        ctx = await resource_context(request, agent_sessions, session_id)
        record = await journal.get(ctx.org_id, session_id, f"frames:{call_id}", "receipt")
        if record is None:
            raise HTTPException(404)
        return JSONResponse(
            content={"frames": record["frames"]},
            headers={"Cache-Control": "private, no-store"},
        )

    @app.get("/api/v1/agent-sessions/{session_id}/events")
    async def read_agent_events(
        request: Request, session_id: UUID, after: int = 0, limit: int = 200
    ) -> dict[str, Any]:
        if after < 0 or not 1 <= limit <= 500:
            raise HTTPException(422)
        ctx = await resource_context(request, agent_sessions, session_id)
        events = await service.events(ctx, session_id, after, limit)
        return {"items": [e.model_dump(mode="json", exclude_none=True) for e in events]}

    @app.get("/api/v1/agent-sessions/{session_id}/stream")
    async def stream_agent_events(
        request: Request, session_id: UUID, after: int | None = None
    ) -> StreamingResponse:
        cursor = _after(request, after)
        ctx = await resource_context(request, agent_sessions, session_id)
        await service.get(ctx, session_id)  # 404 before any bytes are sent

        async def frames() -> AsyncIterator[str]:
            async for frame in tail(
                factory, log, waiter, ctx.org_id, session_id, cursor, poll_seconds=poll_seconds
            ):
                yield frame

        return StreamingResponse(frames(), media_type="text/event-stream", headers=STREAM_HEADERS)

    if commands is not None:

        @app.post("/api/v1/agent-sessions/{session_id}/messages", status_code=202)
        async def send_agent_message(request: Request, session_id: UUID) -> JSONResponse:
            body = await json_body(request, AgentMessageRequestV1, 131072)
            ctx = await resource_context(request, agent_sessions, session_id, write=True)
            text = body.text
            if body.blueprint is not None:
                if blueprint_context is None or select_workflow(text) != "improve":
                    raise HTTPException(
                        422, "Blueprint evidence requires an explicit Improve request"
                    )
                target = await service.get(ctx, session_id)
                evidence = await blueprint_context(ctx, target, body.blueprint)
                text = f"{text}\n\nVerified Blueprint references\n{evidence}"
                if len(text) > 32768:
                    raise HTTPException(422, "Message with Blueprint references is too long")
            event = await commands.send_message(
                ctx,
                session_id,
                text,
                [c.model_dump(mode="json", exclude_none=True) for c in body.context],
                request_key=idempotency_key(request),
            )
            return JSONResponse(status_code=202, content={"seq": event.seq, "turn": event.turn})

        @app.post("/api/v1/agent-sessions/{session_id}/approvals/{approval_id}")
        async def answer_agent_approval(
            request: Request, session_id: UUID, approval_id: str
        ) -> dict[str, Any]:
            body = await json_body(request, AgentApprovalDecisionV1)
            ctx = await resource_context(request, agent_sessions, session_id, write=True)
            row = await commands.resolve_approval(
                ctx, session_id, approval_id, body.decision, scope=body.scope, rule=body.rule
            )
            return {"approval_id": row.approval_id, "status": row.status}

        @app.post("/api/v1/agent-sessions/{session_id}/patches/{patch_id}")
        async def decide_agent_patch(
            request: Request, session_id: UUID, patch_id: str
        ) -> dict[str, Any]:
            body = await json_body(request, AgentPatchDecisionV1)
            ctx = await resource_context(request, agent_sessions, session_id, write=True)
            row = await commands.decide_patch(ctx, session_id, patch_id, body.decision, body.hunks)
            return {"approval_id": row.approval_id, "status": row.status}

        @app.post("/api/v1/agent-sessions/{session_id}/interrupt", status_code=202)
        async def interrupt_agent(request: Request, session_id: UUID) -> JSONResponse:
            ctx = await resource_context(request, agent_sessions, session_id, write=True)
            await commands.interrupt(ctx, session_id)
            return JSONResponse(status_code=202, content={})

        @app.post("/api/v1/agent-sessions/{session_id}/cancel", status_code=202)
        async def cancel_agent(request: Request, session_id: UUID) -> JSONResponse:
            ctx = await resource_context(request, agent_sessions, session_id, write=True)
            await commands.cancel(ctx, session_id)
            return JSONResponse(status_code=202, content={})

        @app.post("/api/v1/agent-sessions/{session_id}/mode")
        async def set_agent_mode(request: Request, session_id: UUID) -> dict[str, Any]:
            body = await json_body(request, AgentModeRequestV1)
            ctx = await resource_context(request, agent_sessions, session_id, write=True)
            await commands.set_mode(ctx, session_id, body.mode)
            return {"mode": body.mode}

        @app.post("/api/v1/agent-sessions/{session_id}/take-over")
        async def set_agent_take_over(request: Request, session_id: UUID) -> dict[str, Any]:
            body = await json_body(request, AgentTakeOverRequestV1)
            ctx = await resource_context(request, agent_sessions, session_id, write=True)
            await commands.set_take_over(ctx, session_id, body.enabled)
            return {"take_over": body.enabled}

        @app.post(
            "/api/v1/agent-sessions/{session_id}/checkpoints/{checkpoint_id}/restore",
            status_code=202,
        )
        async def restore_agent_checkpoint(
            request: Request, session_id: UUID, checkpoint_id: str
        ) -> JSONResponse:
            body = await json_body(request, AgentRestoreRequestV1)
            ctx = await resource_context(request, agent_sessions, session_id, write=True)
            await commands.restore_checkpoint(ctx, session_id, checkpoint_id, body.restore)
            return JSONResponse(status_code=202, content={})

        files = WorkspaceFiles(commands)
        register_fs_routes(
            app,
            WorkspaceFs(files),
            resource_context=resource_context,
            json_body=json_body,
        )

        async def stop_org_machines(org_id: UUID) -> None:
            stop = getattr(commands.workspaces.sandbox, "stop_org", None)
            if stop is not None:
                await stop(org_id)

        if principal is not None and commands.audit is not None and commands.kill is not None:
            register_agent_admin_routes(
                app,
                factory=factory,
                principal=principal,
                json_body=json_body,
                audit=commands.audit,
                kill=commands.kill,
                on_engaged=stop_org_machines,
            )
        if principal is not None:
            register_usage_routes(app, factory=factory, principal=principal)
            built = gallery_from_environment()
            if built is not None:
                gallery, gallery_key = built

                async def authorize_gallery(request: Request) -> None:
                    await principal(request)

                register_gallery_routes(app, gallery, authorize=authorize_gallery, key=gallery_key)
            register_preferences_routes(
                app, factory=factory, principal=principal, json_body=json_body
            )
        register_terminal_route(
            app,
            TerminalService(commands),
            resource_context=resource_context,
            origin=origin,
        )
        register_process_routes(app, ProcessService(commands), resource_context=resource_context)
        register_preview_link_route(app, preview_links, resource_context=resource_context)
        register_network_routes(app, NetworkService(commands), resource_context=resource_context)
        if principal is not None:
            sandbox = commands.workspaces.sandbox
            register_home_routes(
                app,
                factory=factory,
                principal=principal,
                homes=getattr(sandbox, "homes", None),
                in_use=getattr(sandbox, "home_in_use", lambda org, who: False),
            )
        gateway_audit = commands.audit

        async def audit_remote(
            kind: str, ctx: TenantContext, session_id: UUID, subject: str, detail: dict[str, Any]
        ) -> None:
            if gateway_audit is None:
                return
            async with transaction(factory) as s:
                await gateway_audit.append(
                    s,
                    ctx.org_id,
                    kind,
                    subject,
                    detail,
                    session_id=session_id,
                    principal_id=ctx.principal_id,
                )

        register_remote_gateway(
            app,
            remote_targets or NoRemoteTargets(),
            resource_context=resource_context,
            origin=origin,
            audit=audit_remote,
        )

        def refused(status: int, code: str, **extra: Any) -> JSONResponse:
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

        @app.get("/api/v1/agent-sessions/{session_id}/files")
        async def read_agent_file(request: Request, session_id: UUID, path: str) -> JSONResponse:
            ctx = await resource_context(request, agent_sessions, session_id)
            try:
                view = await files.read(ctx, session_id, path)
            except FileError as e:
                return refused(e.status, e.code)
            return JSONResponse(
                content=AgentFileV1(
                    path=view.path,
                    content=view.content,
                    sha256=view.sha256,
                    size=view.size,
                    revision=view.revision,
                ).model_dump(mode="json")
            )

        @app.put("/api/v1/agent-sessions/{session_id}/files")
        async def write_agent_file(request: Request, session_id: UUID) -> JSONResponse:
            body = await json_body(request, AgentFilePutV1, 8 * 1024 * 1024)
            ctx = await resource_context(request, agent_sessions, session_id, write=True)
            try:
                saved = await files.write(ctx, session_id, body.path, body.content, body.base_hash)
            except FileError as e:
                return refused(e.status, e.code)
            except FileSaveConflict as c:
                return refused(
                    409,
                    "workspace_conflict",
                    path=c.path,
                    expected_hash=c.expected,
                    actual_hash=c.actual,
                    author_of_actual=c.author,
                )
            return JSONResponse(
                content=AgentFileSavedV1(
                    path=saved.path, sha256=saved.sha256, revision=saved.revision
                ).model_dump(mode="json")
            )

    return service
