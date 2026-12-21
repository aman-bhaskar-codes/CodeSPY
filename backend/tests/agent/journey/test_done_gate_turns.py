"""An Agent-drives turn is verified before it is called done, and it stops at its ceilings."""

from app.services.agent.done_gate import REPAIR_NOTE

from .support import ScriptedTurn, build_world, call, patch_call


async def drive(world) -> None:
    await world.commands.set_take_over(world.ctx, world.session.id, True)


def error_codes(events) -> list[str]:
    return [e.payload["code"] for e in events if e.type == "error"]


async def test_finishing_after_an_edit_without_tests_is_sent_back_then_called_unverified(
    factory, tmp_path
):
    world = await build_world(
        factory,
        tmp_path,
        [
            ScriptedTurn(tool_calls=[patch_call("c1")]),
            ScriptedTurn(text="Done."),
            ScriptedTurn(text="Done, really."),
            ScriptedTurn(text="Done, I promise."),
        ],
        mode="act",
    )
    await drive(world)
    await world.say("Make main return 2")
    assert await world.status() == "idle"
    assert error_codes(await world.events()) == ["unverified_result"]
    requests = world.model.requests
    assert len(requests) == 4  # the edit, then the answer asked again twice, then the last answer
    assert REPAIR_NOTE not in requests[0].system
    assert REPAIR_NOTE in requests[2].system and REPAIR_NOTE in requests[3].system
    # The note also reaches the model as the last message: a finished answer is not the last word.
    assert (
        requests[1].messages[-1].role != "user" or REPAIR_NOTE not in requests[1].messages[-1].text
    )
    for later in (requests[2], requests[3]):
        assert later.messages[-1].role == "user" and later.messages[-1].text == REPAIR_NOTE


async def test_a_turn_without_edits_ends_at_once_and_ordinary_turns_are_not_gated(
    factory, tmp_path
):
    driving = await build_world(
        factory, tmp_path, [ScriptedTurn(text="Nothing to change.")], mode="act"
    )
    await drive(driving)
    await driving.say("What does main return?")
    assert error_codes(await driving.events()) == [] and len(driving.model.requests) == 1


async def test_a_runaway_turn_stops_at_the_step_ceiling_and_says_so(factory, tmp_path):
    reads = [
        ScriptedTurn(tool_calls=[call(f"r{n}", "read_file", path="src/app.py")]) for n in range(50)
    ]
    world = await build_world(factory, tmp_path, reads, mode="act")
    await drive(world)
    await world.say("Keep looking")
    assert "turn_step_ceiling" in error_codes(await world.events())
    assert await world.status() == "idle"
    assert len(world.model.requests) == 40


async def test_research_tools_exist_only_for_a_driving_session_with_search_configured(
    factory, tmp_path
):
    async def search(query):
        return []

    for driving, configured, expected in [
        (True, True, True),
        (True, False, False),
        (False, True, False),
    ]:
        world = await build_world(factory, tmp_path, [ScriptedTurn(text="ok")], mode="act")
        if configured:
            world.deps.research_search = search
        if driving:
            await drive(world)
        await world.say("Look something up")
        offered = {t.name for t in world.model.requests[0].tools}
        assert ({"web_search", "web_fetch"} <= offered) is expected


async def test_a_repair_edit_is_turned_back_once_with_the_reason_then_goes_through(
    factory, tmp_path
):
    world = await build_world(
        factory,
        tmp_path,
        [
            ScriptedTurn(tool_calls=[patch_call("first")]),
            ScriptedTurn(tool_calls=[patch_call("second")]),
            ScriptedTurn(text="Done."),
            ScriptedTurn(text="Done."),
            ScriptedTurn(text="Done."),
        ],
        mode="act",
    )
    world.deps.local_workflow_routing = True
    await drive(world)
    await world.say("Fix the failing test in main")
    done = {
        e.payload["tool_call_id"]: e.payload["status"]
        for e in await world.events()
        if e.type == "tool.call.completed"
    }
    assert done["first"] == "invalid" and done["second"] == "ok"
    # The model was told why in the result it read next.
    second_request = world.model.requests[1]
    assert any("show the failure" in m.text for m in second_request.messages if m.role == "tool")
