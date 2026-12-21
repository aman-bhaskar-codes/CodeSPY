"""Milestone 0 reproductions: a browser result is not proof unless it asserted something and held.

Each case is the gap named in the audit. They are strict ``xfail`` so the suite stays green today
and fails loudly (forcing the marker out) the day the gate is fixed. Results use the shape the real
browser tool returns (``data["browser_actions"]`` and ``data["page_errors"]``).
"""

import pytest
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


def test_an_observe_and_click_that_asserted_nothing_still_counts_today():
    """Pins current behaviour so the fix is a deliberate, visible change."""
    gate = edited_gate()
    gate.observe(BROWSER, browser(["observe", "click"]))
    assert gate.at_finish().kind == "finish"


@pytest.mark.xfail(strict=True, reason="gap: observe-only is accepted as proof (milestone 2)")
def test_observing_a_page_without_asserting_anything_is_not_proof():
    gate = edited_gate()
    gate.observe(BROWSER, browser(["observe"]))
    assert gate.at_finish().kind != "finish"


@pytest.mark.xfail(strict=True, reason="gap: page errors do not block the verdict (milestone 2)")
def test_an_assertion_that_held_but_threw_a_page_error_is_not_proof():
    gate = edited_gate()
    gate.observe(BROWSER, browser(["click", "assert_visible"], errors=1))
    assert gate.at_finish().kind != "finish"


@pytest.mark.xfail(
    strict=True, reason="gap: a later failed check keeps the earlier pass (milestone 2)"
)
def test_a_later_failed_check_supersedes_an_earlier_success():
    gate = edited_gate()
    gate.observe(BROWSER, browser(["click", "assert_visible"]))
    gate.observe(BROWSER, browser(["click"], status="invalid"))
    assert gate.at_finish().kind != "finish"


@pytest.mark.xfail(
    strict=True, reason="gap: a shell command may change files after a pass (milestone 2)"
)
def test_a_shell_command_after_the_check_invalidates_it():
    gate = edited_gate()
    gate.observe(BROWSER, browser(["click", "assert_visible"]))
    gate.observe("run_command", AgentToolResultV1(status="ok"))
    assert gate.at_finish().kind != "finish"
