"""A browser result is proof only if it asserted something, the page stayed healthy, and it is the
latest outcome. Results use the shape the real browser tool returns (``data["browser_actions"]``
and ``data["page_errors"]``).
"""

from app.contracts.agent_tools import AgentToolResultV1
from app.services.agent.done_gate import DoneGate

BROWSER = "run_session_browser_actions"


def browser(actions: list[str], *, errors: int = 0, status: str = "ok") -> AgentToolResultV1:
    return AgentToolResultV1(
        status=status,  # type: ignore[arg-type]
        data={"browser_actions": actions, "blocked_requests": 0, "page_errors": errors},
    )


def edited_gate() -> DoneGate:
    gate = DoneGate()
    gate.observe("create_file", AgentToolResultV1(status="ok"))
    return gate


def test_clicking_without_asserting_is_not_proof():
    gate = edited_gate()
    gate.observe(BROWSER, browser(["observe", "click"]))
    assert gate.at_finish().kind == "repair"


def test_an_assertion_that_held_on_a_healthy_page_is_proof():
    gate = edited_gate()
    gate.observe(BROWSER, browser(["click", "assert_visible"]))
    assert gate.at_finish().kind == "finish"


def test_a_check_that_failed_then_passed_is_proof_again():
    gate = edited_gate()
    gate.observe(BROWSER, browser(["click"], status="invalid"))
    gate.observe(BROWSER, browser(["click", "assert_visible"]))
    assert gate.at_finish().kind == "finish"


def test_a_result_without_the_executors_facts_keeps_its_old_meaning():
    """An older recording carries no action list: it held, so it still verifies on replay."""
    gate = edited_gate()
    gate.observe(BROWSER, AgentToolResultV1(status="ok"))
    assert gate.at_finish().kind == "finish"


def test_observing_a_page_without_asserting_anything_is_not_proof():
    gate = edited_gate()
    gate.observe(BROWSER, browser(["observe"]))
    assert gate.at_finish().kind != "finish"


def test_an_assertion_that_held_but_threw_a_page_error_is_not_proof():
    gate = edited_gate()
    gate.observe(BROWSER, browser(["click", "assert_visible"], errors=1))
    assert gate.at_finish().kind != "finish"


def test_a_later_failed_check_supersedes_an_earlier_success():
    gate = edited_gate()
    gate.observe(BROWSER, browser(["click", "assert_visible"]))
    gate.observe(BROWSER, browser(["click"], status="invalid"))
    assert gate.at_finish().kind != "finish"


def test_a_shell_command_after_the_check_invalidates_it():
    gate = edited_gate()
    gate.observe(BROWSER, browser(["click", "assert_visible"]))
    gate.observe("run_command", AgentToolResultV1(status="ok"))
    assert gate.at_finish().kind != "finish"


def test_a_page_with_a_missing_linked_file_is_not_proof_even_if_the_assertion_held():
    gate = edited_gate()
    result = browser(["click", "assert_visible"])
    result.data["resources_missing"] = ["/style.css"]
    gate.observe(BROWSER, result)
    assert gate.at_finish().kind == "repair"
