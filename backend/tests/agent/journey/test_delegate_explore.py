"""The main agent hands a question to the explorer through the real loop."""

import os

import pytest
from app.adapters.model.scripted import ScriptedTurn
from app.ports.agent_model import ModelUsage
from app.services.agent.limits import LimitService

from tests.agent.journey.support import build_world, call

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)


@pytest.mark.parametrize("mode", ["plan", "act"])
async def test_a_question_goes_to_the_explorer_and_comes_back_as_one_result(
    factory, tmp_path, mode
):
    limits = LimitService(factory)
    cost = ModelUsage(100, 10, 0, 0, 1000)
    world = await build_world(
        factory,
        tmp_path,
        [
            ScriptedTurn(
                text="Let me ask the explorer.",
                tool_calls=[call("c1", "delegate_explore", question="Where is app.py used?")],
                usage=cost,
            ),
            ScriptedTurn(tool_calls=[call("e1", "read_file", path="src/app.py")], usage=cost),
            ScriptedTurn(text="src/app.py defines the entry point.", usage=cost),
            ScriptedTurn(text="The explorer says app.py is the entry point.", usage=cost),
        ],
        mode=mode,
        limits=limits,
    )
    await world.say("Where is the entry point?", key="k1")
    assert await world.status() == "idle"
    events = await world.events()
    proposed = [e for e in events if e.type == "tool.call.proposed"]
    assert [e.payload["tool"] for e in proposed] == [
        "delegate_explore"
    ]  # the explorer's reads are not shown
    done = [e for e in events if e.type == "tool.call.completed"]
    assert len(done) == 1 and done[0].payload["status"] == "ok"
    # The main agent saw the report as the tool's result.
    final_request = world.model.requests[-1]
    assert any("entry point" in m.text for m in final_request.messages if m.role == "tool")
    # Four model calls were made and all of them are paid for, the explorer's two included.
    assert world.model.calls == 4
    assert await limits.spent_today(world.ctx.org_id) == 4000
