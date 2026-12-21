"""Pictures from a browser check are served only to the session's owner, from the journal."""

import os

import httpx
import pytest
from app.adapters.model.scripted import ScriptedTurn
from app.api.application import ApiSettings, ApplicationPorts, create_app
from app.security.sessions import SessionService

from tests.agent.journey.support import LOG, build_world

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)

FRAMES = [{"index": 0, "label": "1. Click the Add task button", "jpeg_base64": "/9j/4AAQ"}]


async def ready():
    return True


@pytest.fixture
async def env(factory, tmp_path):
    world = await build_world(factory, tmp_path, [ScriptedTurn(text="ok")])
    issued = await SessionService(factory).issue(world.ctx.principal_id)
    app = create_app(
        ApiSettings(environment="test", auth_mode="local_fixture", origin="http://testserver"),
        ApplicationPorts(
            factory,
            world.store,
            world.ctx,
            readiness=ready,
            agent_event_cipher=LOG.cipher,
            agent_commands=world.commands,
            agent_journal=world.journal,
        ),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
        cookies={"codespy_dev": issued.token},
    ) as client:
        yield world, client


def url(world, call="call1"):
    return f"/api/v1/agent-sessions/{world.session.id}/tool-calls/{call}/frames"


async def test_the_owner_gets_the_pictures_and_they_are_not_cached(env):
    world, client = env
    await world.journal.put(
        world.ctx.org_id, world.session.id, "frames:call1", "receipt", "tool", {"frames": FRAMES}
    )
    got = await client.get(url(world))
    assert got.status_code == 200
    assert got.json() == {"frames": FRAMES}
    assert got.headers["cache-control"] == "private, no-store"


async def test_unknown_or_odd_call_ids_are_not_found(env):
    world, client = env
    assert (await client.get(url(world, "nothing"))).status_code == 404
    assert (await client.get(url(world, "a%20b"))).status_code == 404
    assert (await client.get(url(world, "x" * 200))).status_code == 404


async def test_someone_without_a_session_gets_nothing(env):
    world, client = env
    await world.journal.put(
        world.ctx.org_id, world.session.id, "frames:call1", "receipt", "tool", {"frames": FRAMES}
    )
    client.cookies.clear()
    assert (await client.get(url(world))).status_code in {401, 403}


async def test_frames_do_not_count_as_tool_calls(env):
    world, _ = env
    await world.journal.put(
        world.ctx.org_id, world.session.id, "frames:call1", "receipt", "tool", {"frames": FRAMES}
    )
    assert await world.journal.count(world.ctx.org_id, world.session.id, "tool") == 0
