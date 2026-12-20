"""The sessions list says where each session stands: its last reply and what a waiting one asks."""

import os

import pytest
from app.services.agent.sessions import AgentSessionService

from .support import LOG, ScriptedTurn, build_world, call

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)


async def summary(world):
    service = AgentSessionService(world.factory, LOG)
    items = await service.list_for_principal(
        world.ctx.principal_id, world.session.repository_id, 10, org_id=world.ctx.org_id
    )
    return next(i for i in items if i.id == world.session.id)


async def test_a_finished_turn_shows_its_last_reply_on_one_line(factory, tmp_path):
    reply = "All done.\n\nThe tests pass   and the page works. " + "More. " * 80
    world = await build_world(factory, tmp_path, [ScriptedTurn(text=reply)])
    await world.say("Do it")
    item = await summary(world)
    assert item.last_message.startswith("All done. The tests pass and the page works.")
    assert "\n" not in item.last_message and len(item.last_message) <= 200
    assert item.waiting is None


async def test_a_session_waiting_for_the_person_says_what_it_asks(factory, tmp_path):
    turns = [
        ScriptedTurn(
            text="Running it.", tool_calls=[call("r1", "run_command", argv=["echo", "hello"])]
        ),
        ScriptedTurn(text="Done."),
    ]
    world = await build_world(factory, tmp_path, turns, mode="act")
    await world.say("Run echo")
    assert await world.status() == "waiting_approval"
    item = await summary(world)
    assert item.waiting is not None
    assert item.waiting.kind == "tool_call"
    assert item.waiting.title == "Allow run_command"
    assert "echo" in item.waiting.detail
    assert item.waiting.risk in {"low", "medium", "high"}
    assert item.waiting.approval_id == "appr-r1"


async def test_a_session_that_is_not_waiting_asks_nothing(factory, tmp_path):
    world = await build_world(factory, tmp_path, [ScriptedTurn(text="Hi")])
    assert (await summary(world)).waiting is None
