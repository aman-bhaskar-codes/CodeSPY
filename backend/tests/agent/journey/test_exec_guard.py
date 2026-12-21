"""A command may run as long as its plan allows; the runner backstop does not cut it at 20 s."""

import os

import pytest
from app.services.agent import runner
from app.services.agent.tools.registry import TOOL_SECONDS

from .support import ScriptedTurn, build_world, call

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)


async def test_the_backstop_for_a_command_follows_the_plans_own_limit(
    factory, tmp_path, monkeypatch
):
    seen: list[float] = []
    real = runner.guarded

    async def spy(name, work, seconds=TOOL_SECONDS):
        seen.append(seconds)
        return await real(name, work, seconds)

    monkeypatch.setattr(runner, "guarded", spy)
    turns = [
        ScriptedTurn(tool_calls=[call("t1", "run_tests", timeout_s=300)]),
        ScriptedTurn(text="ok"),
    ]
    world = await build_world(factory, tmp_path, turns, mode="act")
    await world.commands.set_take_over(world.ctx, world.session.id, True)
    await world.say("Run the tests")
    assert max(seen) >= 300  # not the 20 seconds a quick read gets
