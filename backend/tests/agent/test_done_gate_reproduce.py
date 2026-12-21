"""A repair must see the failure before its first edit; asking is refused once, never forever."""

from app.contracts.agent_tools import AgentToolResultV1, TestSummaryV1
from app.services.agent.done_gate import REPRODUCE_NOTE, DoneGate


def a_test_run(*, passed: int, failed: int) -> AgentToolResultV1:
    return AgentToolResultV1(
        status="ok",
        tests=TestSummaryV1(runner="pytest", passed=passed, failed=failed, skipped=0, failures=()),
    )


def repair_gate() -> DoneGate:
    return DoneGate(must_reproduce=True)


def test_the_first_edit_of_a_repair_is_turned_back_until_a_failure_was_seen():
    gate = repair_gate()
    assert gate.before_edit("apply_patch") == REPRODUCE_NOTE
    gate.observe("apply_patch", AgentToolResultV1(status="invalid", error_code="reproduce_first"))
    assert gate.before_edit("apply_patch") is None  # asked once, then it may go on


def test_a_failing_run_before_any_edit_is_the_reproduction():
    gate = repair_gate()
    gate.observe("run_tests", a_test_run(passed=3, failed=1))
    assert gate.reproduced and gate.before_edit("apply_patch") is None


def test_a_passing_run_before_the_edit_reproduces_nothing():
    gate = repair_gate()
    gate.observe("run_tests", a_test_run(passed=4, failed=0))
    assert not gate.reproduced and gate.before_edit("create_file") == REPRODUCE_NOTE


def test_a_failure_seen_only_after_an_edit_is_not_a_reproduction():
    gate = repair_gate()
    gate.observe("apply_patch", AgentToolResultV1(status="ok"))
    gate.observe("run_tests", a_test_run(passed=3, failed=1))
    assert not gate.reproduced


def test_turns_that_are_not_repairs_are_never_turned_back_and_reads_never_are():
    assert DoneGate().before_edit("apply_patch") is None
    assert repair_gate().before_edit("read_file") is None
