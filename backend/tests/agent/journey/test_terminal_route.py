# ruff: noqa: ASYNC110, S105, S107, E501
"""The terminal WebSocket against the real application, a real server socket and the fake sandbox."""

import asyncio
import json
import os
from contextlib import asynccontextmanager

import pytest
import uvicorn
import websockets
from app.adapters.model.scripted import ScriptedTurn
from app.api.application import ApiSettings, ApplicationPorts, create_app
from app.contracts.workspace import FileChangeV1
from app.security.sessions import SessionService
from sqlalchemy import update
from websockets.exceptions import ConnectionClosed, InvalidStatus

from tests.agent.journey.support import LOG, build_world

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head (revision 0054)",
)

ORIGIN = "http://127.0.0.1"


async def ready():
    return True


class Terminal:
    def __init__(self, ws):
        self.ws = ws

    async def type(self, text: str) -> None:
        await self.ws.send(text.encode())

    async def until(self, text: str, seconds: float = 5) -> str:
        seen = ""
        async with asyncio.timeout(seconds):
            while text not in seen:
                frame = await self.ws.recv()
                if isinstance(frame, bytes):
                    seen += frame.decode(errors="replace")
        return seen

    async def exit_frame(self, seconds: float = 5) -> dict:
        async with asyncio.timeout(seconds):
            while True:
                frame = await self.ws.recv()
                if isinstance(frame, str):
                    return json.loads(frame)


class Env:
    def __init__(self, world, port, token):
        self.world, self.port, self.token = world, port, token
        self.path = f"/api/v1/agent-sessions/{world.session.id}/terminal"

    @asynccontextmanager
    async def connect(self, *, origin=ORIGIN, token="default", query="", session_path=None):
        headers = {}
        if origin is not None:
            headers["Origin"] = origin
        cookie = self.token if token == "default" else token
        if cookie:
            headers["Cookie"] = f"codespy_dev={cookie}"
        url = f"ws://127.0.0.1:{self.port}{session_path or self.path}{query}"
        async with websockets.connect(url, additional_headers=headers) as ws:
            yield Terminal(ws)

    async def events(self, kind):
        return [e for e in await self.world.events() if e.type == kind]


@pytest.fixture
async def env(factory, tmp_path):
    world = await build_world(factory, tmp_path, [ScriptedTurn(text="ok")])
    issued = await SessionService(factory).issue(world.ctx.principal_id)
    app = create_app(
        ApiSettings(environment="test", auth_mode="local_fixture", origin=ORIGIN),
        ApplicationPorts(
            factory,
            world.store,
            world.ctx,
            readiness=ready,
            agent_event_cipher=LOG.cipher,
            agent_commands=world.commands,
        ),
    )
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", lifespan="off")
    )
    task = asyncio.create_task(server.serve())
    async with asyncio.timeout(10):
        while not server.started:
            await asyncio.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield Env(world, port, issued.token)
    server.should_exit = True
    await task


async def test_a_person_types_in_their_sandbox_and_the_session_records_it_opened_and_closed(env):
    async with env.connect() as term:
        await term.type("hello")
        await term.until("hello")
        await term.type("\nexit 4\n")
        frame = await term.exit_frame()
    assert frame == {"type": "exit", "code": 4, "ended_by": None}
    opened = await env.events("terminal.opened")
    closed = await env.events("terminal.closed")
    assert len(opened) == len(closed) == 1
    assert closed[0].payload["owner"] == "user" and closed[0].payload["exit_code"] == 4


async def test_files_the_shell_changed_become_one_revision_by_the_person(env):
    world = env.world
    async with env.connect() as term:
        await term.until("")  # connected
        workspace = await world.workspaces.open(
            world.ctx, world.session.id, world.session.repository_id, world.session.snapshot_id
        )
        # What the shell does inside the sandbox, without going through the edit tools.
        await world.sandbox.write_files(
            workspace.handle, (FileChangeV1(op="write", path="made.txt", content=b"typed\n"),)
        )
        await term.type("\x04")
        await term.exit_frame()
    revisions = await env.events("workspace.revision")
    assert revisions and revisions[-1].payload["author"] == "user"
    assert "made.txt" in revisions[-1].payload["changed_paths"]


async def test_resize_messages_reach_the_shell_and_bad_ones_are_ignored(env):
    async with env.connect() as term:
        await term.ws.send(json.dumps({"type": "resize", "cols": 120, "rows": 40}))
        await term.ws.send(json.dumps({"type": "resize", "cols": 1, "rows": 1}))
        await term.ws.send("not json")
        await asyncio.sleep(0.2)
        assert env.world.sandbox.terminals[-1].size == (120, 40)
        await term.type("\x04")
        await term.exit_frame()


async def test_another_origin_no_login_and_other_sessions_are_refused_before_any_shell(env):
    for kwargs in (
        {"origin": "http://evil.example"},
        {"origin": None},
        {"token": None},
        {"token": "not-a-session"},
        {"session_path": "/api/v1/agent-sessions/00000000-0000-4000-8000-000000000000/terminal"},
    ):
        with pytest.raises((InvalidStatus, ConnectionClosed)):
            async with env.connect(**kwargs) as term:
                await term.until("never")
    assert env.world.sandbox.terminals == []
    assert await env.events("terminal.opened") == []


async def test_a_session_has_at_most_two_terminals_and_a_closed_one_frees_its_place(env):
    async with env.connect() as first, env.connect() as second:
        await first.type("a")
        await second.type("b")
        await first.until("a")
        with pytest.raises((InvalidStatus, ConnectionClosed)):
            async with env.connect() as third:
                await third.until("never")
        await first.type("\x04")
        await first.exit_frame()
        async with env.connect() as again:
            await again.type("c")
            await again.until("c")
            await again.type("\x04")
            await again.exit_frame()
        await second.type("\x04")
        await second.exit_frame()


async def test_a_dropped_connection_ends_the_shell_and_records_the_close(env):
    async with env.connect() as term:
        await term.type("x")
        await term.until("x")
    async with asyncio.timeout(5):
        while not await env.events("terminal.closed"):
            await asyncio.sleep(0.05)
    assert env.world.sandbox.terminals[-1].exit_code is None  # ended by the person leaving


async def test_an_oversized_input_frame_ends_the_connection(env):
    with pytest.raises(ConnectionClosed):
        async with env.connect() as term:
            await term.ws.send(b"x" * (64 * 1024 + 1))
            async with asyncio.timeout(5):
                while True:
                    await term.ws.recv()


async def test_a_finished_session_has_no_terminal(env, factory):
    from app.models.agent_tables import agent_sessions

    async with factory() as s, s.begin():
        await s.execute(
            update(agent_sessions)
            .where(agent_sessions.c.id == env.world.session.id)
            .values(status="completed")
        )
    with pytest.raises((InvalidStatus, ConnectionClosed)):
        async with env.connect() as term:
            await term.until("never")
    assert env.world.sandbox.terminals == []
