"""The done-gate: verify before done, and per-turn ceilings, for Agent-drives turns."""

from app.contracts.agent_tools import AgentToolResultV1, TestSummaryV1
from app.services.agent.done_gate import REPAIR_NOTE, DoneGate, TurnCeilings


def ok(**extra) -> AgentToolResultV1:
    return AgentToolResultV1(status="ok", **extra)


def passing(passed=3, failed=0) -> AgentToolResultV1:
    return ok(tests=TestSummaryV1(runner="pytest", passed=passed, failed=failed, skipped=0))


def test_a_turn_without_edits_may_finish():
    gate = DoneGate()
    gate.observe("read_file", ok())
    assert gate.at_finish().kind == "finish"


def test_an_edit_without_a_passing_run_is_sent_back_twice_then_called_unverified():
    gate = DoneGate()
    gate.observe("apply_patch", ok())
    first, second, third = gate.at_finish(), gate.at_finish(), gate.at_finish()
    assert [d.kind for d in (first, second, third)] == ["repair", "repair", "unverified"]
    assert first.message == REPAIR_NOTE and gate.note == REPAIR_NOTE
    assert "unverified" in third.message


def test_a_passing_run_after_the_last_edit_lets_the_turn_finish_and_clears_the_note():
    gate = DoneGate()
    gate.observe("create_file", ok())
    assert gate.at_finish().kind == "repair"
    gate.observe("run_tests", passing())
    assert gate.note == "" and gate.at_finish().kind == "finish"


def test_a_failing_run_does_not_count_and_a_later_edit_resets_verification():
    gate = DoneGate()
    gate.observe("apply_patch", ok())
    gate.observe("run_tests", passing(passed=2, failed=1))
    assert gate.at_finish().kind == "repair"
    gate.observe("run_tests", passing())
    gate.observe("apply_patch", ok())
    assert gate.at_finish().kind == "repair"


def test_a_run_that_ran_nothing_is_not_a_receipt():
    gate = DoneGate()
    gate.observe("apply_patch", ok())
    gate.observe("run_tests", passing(passed=0))
    assert gate.at_finish().kind == "repair"


def test_a_failed_edit_is_not_a_change():
    gate = DoneGate()
    gate.observe("apply_patch", AgentToolResultV1(status="invalid"))
    assert gate.at_finish().kind == "finish"


def test_ceilings_name_what_was_hit():
    now = [0.0]
    gate = DoneGate(TurnCeilings(max_steps=3, max_tools=2, max_seconds=10), clock=lambda: now[0])
    assert gate.ceiling_hit(0) is None
    assert gate.ceiling_hit(3) == "turn_step_ceiling"
    gate.observe("read_file", ok())
    gate.observe("grep", ok())
    assert gate.ceiling_hit(1) == "turn_tool_ceiling"
    now[0] = 11
    gate = DoneGate(TurnCeilings(max_seconds=10), clock=lambda: now[0] - 11)
    now[0] = 22
    assert gate.ceiling_hit(0) == "turn_time_ceiling"


def test_a_browser_check_that_held_verifies_a_page_and_a_later_edit_resets_it():
    gate = DoneGate()
    gate.observe("create_file", ok())
    gate.observe("run_session_browser_actions", AgentToolResultV1(status="invalid"))
    assert gate.at_finish().kind == "repair"  # a failed assertion is not proof
    gate.observe("run_session_browser_actions", ok())
    assert gate.note == "" and gate.at_finish().kind == "finish"
    gate.observe("apply_patch", ok())
    assert gate.at_finish().kind == "repair"


def test_a_build_and_preview_turn_owes_a_browser_check_even_without_a_tracked_edit():
    gate = DoneGate(needs_check=True)
    gate.observe("run_command", ok())  # files written by a shell command are not tracked edits
    assert gate.at_finish().kind == "repair"
    gate.observe("run_session_browser_actions", ok())
    assert gate.at_finish().kind == "finish"
    assert DoneGate().at_finish().kind == "finish"  # an ordinary turn is not held


def browser(*actions, status="ok", **data) -> AgentToolResultV1:
    return AgentToolResultV1(
        status=status, data={"browser_actions": list(actions), "blocked": 0, **data}
    )


def test_a_check_with_no_assertion_is_named_in_the_note_with_an_example_to_copy():
    gate = DoneGate()
    gate.observe("create_file", ok())
    gate.observe("run_session_browser_actions", browser("viewport", "fill", "click", "observe"))
    note = gate.at_finish().message
    assert "viewport, fill, click, observe" in note and "no assert_ step" in note
    assert '"assert_visible"' in note and '"reload"' in note
    assert note == gate.note and note != REPAIR_NOTE


def test_a_failed_check_page_errors_and_missing_links_each_get_their_own_reason():
    cases = [
        (AgentToolResultV1(status="invalid"), "failed or was rejected"),
        (browser("assert_visible", page_errors=2), "script errors"),
        (browser("assert_visible", resources_missing=["/app.js"]), "files that do not exist"),
    ]
    for result, reason in cases:
        gate = DoneGate()
        gate.observe("create_file", ok())
        gate.observe("run_session_browser_actions", result)
        assert reason in gate.at_finish().message


def test_a_turn_with_no_browser_check_keeps_the_general_note_and_a_pass_clears_the_gap():
    gate = DoneGate()
    gate.observe("create_file", ok())
    assert gate.at_finish().message == REPAIR_NOTE
    gate = DoneGate()
    gate.observe("create_file", ok())
    gate.observe("run_session_browser_actions", browser("click"))
    gate.observe("run_session_browser_actions", browser("click", "assert_visible"))
    assert gate.browser_gap == "" and gate.at_finish().kind == "finish"
