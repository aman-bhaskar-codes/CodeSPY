"""The terminal WebSocket: one browser tab, one shell in the session's sandbox.

Frames from the browser: binary is keystrokes; text is a JSON control message, ``{"type":
"resize","cols":N,"rows":N}``. Frames to the browser: binary is terminal output; a final text frame
``{"type":"exit","code":N|null,"ended_by":"lifetime"|"idle"|"disk"|null}`` says why it ended.

A browser sends cookies on a WebSocket handshake from any page, and there is no request header to
carry a CSRF token, so the handshake must come from this application's own origin; a missing or
different Origin is refused before the connection is accepted.
"""

import asyncio
import contextlib
import json
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from app.contracts.workspace import TerminalSpecV1
from app.domain.errors import InvalidTransition, PersistenceError
from app.domain.scope import TenantContext
from app.models.agent_tables import agent_sessions
from app.ports.sandbox import SandboxError
from app.services.agent.terminal import OpenTerminal, TerminalRefused, TerminalService
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

MAX_INPUT_FRAME = 64 * 1024
MAX_CONTROL_FRAME = 1024

# Close codes: 1000 normal, 1008 policy (refused), 1011 server error, 4429 too many terminals.
CLOSE_REFUSED = 1008
CLOSE_BUSY = 4429


async def _pump_output(ws: WebSocket, opened: OpenTerminal) -> None:
    while chunk := await opened.terminal.read():
        await ws.send_bytes(chunk)


async def _pump_input(ws: WebSocket, opened: OpenTerminal) -> None:
    while True:
        message = await ws.receive()
        if message["type"] == "websocket.disconnect":
            return
        data = message.get("bytes")
        if data is not None:
            if len(data) > MAX_INPUT_FRAME:
                return
            await opened.terminal.write(data)
            continue
        text = message.get("text") or ""
        if len(text) > MAX_CONTROL_FRAME:
            return
        try:
            control = json.loads(text)
            if control.get("type") == "resize":
                spec = TerminalSpecV1(cols=control["cols"], rows=control["rows"])
                await opened.terminal.resize(spec.cols, spec.rows)
        except (ValueError, KeyError, TypeError, ValidationError):
            continue  # an unusable control message is ignored


def register_terminal_route(
    app: FastAPI,
    service: TerminalService,
    *,
    resource_context: Callable[..., Awaitable[TenantContext]],
    origin: str | None,
) -> None:
    @app.websocket("/api/v1/agent-sessions/{session_id}/terminal")
    async def terminal(ws: WebSocket, session_id: UUID, cols: int = 80, rows: int = 24) -> None:
        if origin is not None and ws.headers.get("origin") != origin:
            await ws.close(code=CLOSE_REFUSED)
            return
        try:
            spec = TerminalSpecV1(cols=cols, rows=rows)
            # The tenant checks read the login cookie from a request; this handshake is one.
            handshake = Request({**ws.scope, "type": "http", "method": "GET"})
            ctx = await resource_context(handshake, agent_sessions, session_id, write=True)
        except (ValidationError, HTTPException, PersistenceError):
            await ws.close(code=CLOSE_REFUSED)
            return
        try:
            opened = await service.open(ctx, session_id, spec)
        except TerminalRefused:
            await ws.close(code=CLOSE_BUSY)
            return
        except (InvalidTransition, PersistenceError, SandboxError):
            await ws.close(code=CLOSE_REFUSED)
            return
        await ws.accept()
        tasks: list[asyncio.Task[Any]] = [
            asyncio.create_task(_pump_output(ws, opened)),
            asyncio.create_task(_pump_input(ws, opened)),
        ]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            output_ended = tasks[0] in done
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await opened.finish()
            if output_ended:
                with contextlib.suppress(WebSocketDisconnect, RuntimeError):
                    await ws.send_text(
                        json.dumps(
                            {
                                "type": "exit",
                                "code": opened.terminal.exit_code,
                                "ended_by": opened.terminal.ended_by,
                            }
                        )
                    )
                    await ws.close(code=1000)
        finally:
            for task in tasks:
                task.cancel()
            await opened.finish()
            with contextlib.suppress(RuntimeError, WebSocketDisconnect):
                await ws.close()
