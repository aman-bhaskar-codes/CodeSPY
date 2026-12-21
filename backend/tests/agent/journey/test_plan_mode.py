# ruff: noqa: E501
"""Plan mode: read, propose a plan, wait for the person; approval switches the session to act mode."""

import functools
import os
from datetime import timedelta

import pytest
from app.adapters.model.scripted import ScriptedTurn

from tests.agent.journey.support import build_world, call, patch_call

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head (revision 0052)",
)

READ = {
    "list_dir",
    "read_file",
    "glob",
    "grep",
    "find_symbol",
    "search_semantic",
    "git_status",
    "git_diff",
    "delegate_explore",
    "load_skill",
    "cite_claim",
}
STEPS = [{"title": "Change main() to return 2"}, {"title": "Run the tests"}]


def plan_call(call_id: str = "p1", **args):
    return call(call_id, "propose_plan", **({"steps": STEPS, "summary": "Fix the test"} | args))


def tool_names(request) -> set[str]:
    return {t.name for t in request.tools}


def last_tool_text(world) -> str:
    return next(m for m in reversed(world.model.requests[-1].messages) if m.role == "tool").text


async def mode(world) -> str:
    return (await world.control.load(world.ctx.org_id, world.session.id)).mode


async def test_plan_mode_offers_the_read_tools_and_propose_plan_only(factory, tmp_path):
    world = await build_world(factory, tmp_path, [ScriptedTurn(text="Nothing to do.")], mode="plan")
    await world.say("Look around")
    assert tool_names(world.model.requests[0]) == READ | {"propose_plan"}


async def test_a_proposed_plan_parks_the_session_on_an_approval_of_kind_plan(factory, tmp_path):
    world = await build_world(
        factory, tmp_path, [ScriptedTurn(tool_calls=[plan_call()])], mode="plan"
    )
    await world.say("Fix the test")
    assert await world.status() == "waiting_approval" and await mode(world) == "plan"
    events = await world.events()
    [proposed] = [e for e in events if e.type == "plan.proposed"]
    assert proposed.payload["plan_id"] == "p1" and proposed.payload["requires_approval"] is True
    assert proposed.payload["steps"] == [
        {"id": "s1", "title": "Change main() to return 2", "status": "pending"},
        {"id": "s2", "title": "Run the tests", "status": "pending"},
    ]
    [call_event] = [e for e in events if e.type == "tool.call.proposed"]
    assert call_event.payload["tool"] == "propose_plan"
    [pending] = await world.approvals.pending(world.ctx.org_id, world.session.id)
    assert (pending.approval_id, pending.subject_kind, pending.subject_ref) == (
        "appr-p1",
        "plan",
        "p1",
    )
    assert (await world.types())[-3:] == ["plan.proposed", "approval.requested", "session.status"]


async def test_an_approved_plan_switches_to_act_mode_and_the_same_turn_may_edit(factory, tmp_path):
    world = await build_world(
        factory,
        tmp_path,
        [
            ScriptedTurn(tool_calls=[plan_call()]),
            ScriptedTurn(text="Following the plan.", tool_calls=[patch_call("c2")]),
            ScriptedTurn(text="Done."),
        ],
        mode="plan",
    )
    await world.say("Fix the test")
    await world.answer("appr-p1")
    assert [o.kind for o in await world.scheduler.drain()] == [
        "parked"
    ]  # the patch needs its own approval
    assert await mode(world) == "act" and await world.status() == "waiting_approval"
    assert {"apply_patch", "run_command", "run_tests"} <= tool_names(world.model.requests[1])
    assert "propose_plan" not in tool_names(world.model.requests[1])

    types = await world.types()
    tail = types[types.index("plan.decided") - 2 :]
    assert tail[:6] == [
        "approval.resolved",
        "session.status",
        "plan.decided",
        "session.mode.changed",
        "tool.call.completed",
        "session.limits",
    ]
    events = await world.events()
    [decided] = [e for e in events if e.type == "plan.decided"]
    assert decided.payload["decision"] == "approved" and decided.payload["plan_id"] == "p1"
    [changed] = [e for e in events if e.type == "session.mode.changed"]
    assert changed.payload == {"mode": "act", "by": "user"}

    await world.answer("appr-c2")
    assert [o.kind for o in await world.scheduler.drain()] == ["finished"]
    assert any(
        e.type == "diff.decided" and e.payload["decision"] == "applied"
        for e in await world.events()
    )
    told = next(m for m in world.model.requests[1].messages if m.role == "tool").text
    assert (
        told
        == "The plan was approved. You are now in act mode and may change files and run commands; follow the plan."
    )


async def test_a_rejected_plan_leaves_plan_mode_and_tells_the_model(factory, tmp_path):
    world = await build_world(
        factory,
        tmp_path,
        [ScriptedTurn(tool_calls=[plan_call()]), ScriptedTurn(text="What would you like instead?")],
        mode="plan",
    )
    await world.say("Fix the test")
    await world.answer("appr-p1", "rejected")
    assert [o.kind for o in await world.scheduler.drain()] == ["finished"]
    assert await mode(world) == "plan"
    events = await world.events()
    [decided] = [e for e in events if e.type == "plan.decided"]
    assert decided.payload["decision"] == "rejected"
    assert not [e for e in events if e.type == "session.mode.changed"]
    assert (
        last_tool_text(world)
        == "[denied] The person rejected the plan. Do not act; ask what they want."
    )
    assert "apply_patch" not in tool_names(world.model.requests[1])


async def test_an_unanswered_plan_expires_and_is_denied(factory, tmp_path):
    world = await build_world(
        factory,
        tmp_path,
        [ScriptedTurn(tool_calls=[plan_call()]), ScriptedTurn(text="Waiting for you.")],
        mode="plan",
    )
    world.approvals.request = functools.partial(world.approvals.request, ttl=timedelta(seconds=-5))
    await world.say("Fix the test")
    assert (await world.runner.run(world.ctx, world.session.id)).kind == "finished"
    events = await world.events()
    assert [e.payload["decision"] for e in events if e.type == "approval.resolved"] == ["expired"]
    assert await mode(world) == "plan" and not [
        e for e in events if e.type == "session.mode.changed"
    ]
    assert last_tool_text(world).startswith(
        "[denied] "
    ) and "did not answer in time" in last_tool_text(world)


async def test_a_restart_after_the_mode_switch_repeats_no_event(factory, tmp_path):
    world = await build_world(
        factory,
        tmp_path,
        [ScriptedTurn(tool_calls=[plan_call()]), ScriptedTurn(text="Done.")],
        mode="plan",
    )
    await world.say("Fix the test")
    await world.approvals.resolve(
        world.ctx.org_id,
        world.session.id,
        "appr-p1",
        decision="approved",
        by=world.ctx.principal_id,
    )

    real = world.runner._finish_tool
    state = {"armed": True}

    async def dying(run, call_, result):
        if state["armed"]:
            state["armed"] = False
            raise RuntimeError("the worker was killed")
        await real(run, call_, result)

    world.runner._finish_tool = dying  # type: ignore[method-assign]
    with pytest.raises(RuntimeError):
        await world.runner.run(world.ctx, world.session.id)
    assert await mode(world) == "act"  # the switch happened, the result was never written
    before = await world.types()

    world.runner._finish_tool = real  # type: ignore[method-assign]
    assert (await world.runner.run(world.ctx, world.session.id)).kind == "finished"
    after = await world.types()
    assert after[: len(before)] == before
    for once in (
        "plan.proposed",
        "plan.decided",
        "session.mode.changed",
        "approval.requested",
        "approval.resolved",
    ):
        assert after.count(once) == 1, once
    assert after.count("tool.call.proposed") == 1 and after.count("tool.call.completed") == 1
    assert "plan was approved" in last_tool_text(world)


async def test_propose_plan_is_unknown_in_act_mode(factory, tmp_path):
    world = await build_world(
        factory,
        tmp_path,
        [ScriptedTurn(tool_calls=[plan_call()]), ScriptedTurn(text="Ok.")],
        mode="act",
    )
    await world.say("Do it")
    assert "propose_plan" not in tool_names(world.model.requests[0])
    types = await world.types()
    assert "plan.proposed" not in types and "approval.requested" not in types
    assert last_tool_text(world).startswith("[invalid] ") and "propose_plan" in last_tool_text(
        world
    )
    assert await mode(world) == "act"


@pytest.mark.parametrize("steps", [[], [{"title": f"step {n}"} for n in range(21)]])
async def test_a_plan_with_no_steps_or_too_many_is_invalid(factory, tmp_path, steps):
    world = await build_world(
        factory,
        tmp_path,
        [ScriptedTurn(tool_calls=[plan_call(steps=steps)]), ScriptedTurn(text="Retrying later.")],
        mode="plan",
    )
    await world.say("Fix the test")
    assert await world.status() == "idle"
    types = await world.types()
    assert "plan.proposed" not in types and "approval.requested" not in types
    assert last_tool_text(world).startswith("[invalid] Invalid arguments.")
    assert await mode(world) == "plan"
