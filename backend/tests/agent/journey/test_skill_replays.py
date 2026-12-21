# ruff: noqa: E501
"""Every bundled skill, replayed as a recorded session: loaded by name, shown to the model, granting nothing.

For each skill a scripted model loads it, and the next model request must carry the pinned text (and the
skill's own verification line) as the tool's answer. A skill that names a verification step then has the
agent run it. Nothing in a skill asks for an approval, and nothing it says adds a tool.
"""

import pytest
from app.agents.workflow_skills import DIGESTS, load_skill_definition
from app.ports.agent_model import ModelRequest

from .support import ScriptedTurn, build_world, call
from .test_takeover_demo import report


def shown_to_the_model(name: str):
    skill = load_skill_definition(name)

    def check(request: ModelRequest) -> None:
        answers = [m.text for m in request.messages if m.role == "tool" and m.tool_call_id == "s1"]
        assert len(answers) == 1
        assert skill.body in answers[0]
        for step in skill.verify:
            assert f"Verify with: {step}" in answers[0] or step in answers[0]

    return check


@pytest.mark.parametrize("name", sorted(DIGESTS))
async def test_a_skill_is_loaded_shown_and_asks_for_nothing(name, factory, tmp_path):
    skill = load_skill_definition(name)
    runs_tests = any("run_tests" in step for step in skill.verify)
    turns = [
        ScriptedTurn(
            text=f"Loading {name}.",
            tool_calls=[("s1", "load_skill", f'{{"name": "{name}"}}')],
        ),
        ScriptedTurn(
            text="Following its verification step." if runs_tests else "Following it.",
            tool_calls=[call("t1", "run_tests")] if runs_tests else [],
            inspect=shown_to_the_model(name),
        ),
    ]
    if runs_tests:
        turns.append(ScriptedTurn(text="The tests pass."))
    world = await build_world(factory, tmp_path, turns, mode="act")
    world.sandbox.script_all(lambda request, files: report(0))
    await world.commands.set_take_over(world.ctx, world.session.id, True)
    await world.say(f"Use the {name} skill.")

    events = await world.events()
    assert await world.status() == "idle"
    assert "approval.requested" not in [e.type for e in events]
    assert [e.payload["code"] for e in events if e.type == "error"] == []
    done = {
        e.payload["tool_call_id"]: (e.payload["status"], e.payload["summary"])
        for e in events
        if e.type == "tool.call.completed"
    }
    assert done["s1"] == ("ok", f"skill {name}")
    if runs_tests:
        assert done["t1"][0] == "ok"
        assert [
            (e.payload["passed"], e.payload["failed"]) for e in events if e.type == "test.result"
        ] == [(1, 0)]
    # loading changed nothing: no file was touched
    assert "patch.proposed" not in [e.type for e in events]
