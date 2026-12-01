"""A decision submitted twice is applied once and the second submission is refused (S-8)."""

import os

import pytest
from app.adapters.model.scripted import ScriptedTurn
from app.adapters.sandbox.fake import ScriptedExec
from app.domain.errors import InvalidTransition

from tests.agent.journey.support import build_world, call, patch_call

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)


async def test_approving_twice_runs_the_command_once_and_a_second_approval_is_refused(
    factory, tmp_path
):
    turns = [
        ScriptedTurn(text="Building.", tool_calls=[call("c1", "run_command", argv=["build"])]),
        ScriptedTurn(text="Done."),
    ]
    world = await build_world(factory, tmp_path, turns, mode="act")
    world.sandbox.script(("build",), ScriptedExec(stdout="ok\n"))
    await world.say("Build it", key="k1")
    pending = [e for e in await world.events() if e.type == "approval.requested"]
    approval_id = pending[0].payload["approval_id"]
    await world.answer(approval_id, "approved")
    with pytest.raises(InvalidTransition):  # the same decision again
        await world.answer(approval_id, "approved")
    with pytest.raises(InvalidTransition):  # and the opposite one
        await world.answer(approval_id, "rejected")
    await world.scheduler.drain()
    assert len(world.sandbox.exec_calls) == 1
    resolved = [e for e in await world.events() if e.type == "approval.resolved"]
    assert len(resolved) == 1 and resolved[0].payload["decision"] == "approved"


async def test_a_patch_decided_twice_is_applied_once(factory, tmp_path):
    turns = [
        ScriptedTurn(text="Fixing.", tool_calls=[patch_call("c1")]),
        ScriptedTurn(text="Fixed."),
    ]
    world = await build_world(factory, tmp_path, turns, mode="act")
    await world.say("Change app.py", key="k1")
    pending = [e for e in await world.events() if e.type == "approval.requested"]
    patch_id = pending[0].payload.get("subject_ref")
    approval_id = pending[0].payload["approval_id"]
    await world.commands.decide_patch(
        world.ctx, world.session.id, patch_id or approval_id.removeprefix("appr-"), "apply"
    )
    with pytest.raises(InvalidTransition):
        await world.commands.decide_patch(
            world.ctx, world.session.id, patch_id or approval_id.removeprefix("appr-"), "apply"
        )
    await world.scheduler.drain()
    revisions = [e for e in await world.events() if e.type == "workspace.revision"]
    assert len(revisions) == 1
