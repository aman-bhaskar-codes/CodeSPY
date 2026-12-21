"""The done-gate for turns where the person has handed the agent the wheel ("Agent drives").

With nobody watching each step, a turn must not end by the agent merely saying it is done:

* **Verify receipt.** If the agent changed files and has not had a passing ``run_tests`` (or, for a
  web page, a browser check whose assertions all held) since its last change, it is sent back to
  verify (at most ``max_repairs`` times). If it still has none, the turn ends with an
  ``unverified_result`` error event, so the screen says the work was not verified instead of
  showing a confident answer.
* **Ceilings.** One turn may take at most ``max_steps`` model steps, ``max_tools`` tool calls and
  ``max_seconds`` of wall time; past that the turn stops and says which ceiling it hit. These are
  per turn, on top of the per-session limits that always apply.

The gate holds no secrets and does no I/O; the runner feeds it every finished tool call and asks it
two questions: may the turn go on, and may the turn end now.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from app.contracts.agent_tools import AgentToolResultV1

EDIT_TOOLS = frozenset({"apply_patch", "create_file", "delete_path", "move_path"})
VERIFY_TOOL = "run_tests"
#: A React build is a verification too: its success means typecheck, tests and the bundle passed.
VERIFY_TOOLS = frozenset({VERIFY_TOOL, "build_react_app"})
#: A page has no test runner: a browser check whose assertions all held is its proof.
BROWSER_CHECK_TOOL = "run_session_browser_actions"

#: Tools that can change the workspace without being a tracked edit.
MAY_CHANGE_FILES = frozenset({"run_command"})


def browser_check_proves(result: AgentToolResultV1) -> bool:
    """Whether one browser result is proof: it ran, asserted something, and the page stayed healthy.

    A result without the executor's facts (an older recording) keeps its old meaning: it held.
    """
    if result.status != "ok":
        return False
    actions = result.data.get("browser_actions")
    if actions is None:
        return True
    asserted = any(str(action).startswith("assert_") for action in actions)
    broken_links = result.data.get("resources_missing")
    return asserted and not result.data.get("page_errors") and not broken_links


REPAIR_NOTE = (
    "You changed files in this turn but no test run has passed since your last change. Before you "
    "finish, run the tests with run_tests and fix any failure. For a web page, check it in the "
    "browser with run_session_browser_actions instead: use the page like a person would, then end "
    "the batch with assert_visible on what they should now see (and an assert after a reload if it "
    "must persist). Clicking or observing alone is not a check. If you cannot test or check this "
    "work, say so plainly in your answer instead of claiming it is verified."
)


#: Why the last browser check did not count, in words the model can act on.
BROWSER_GAPS = {
    "unasserted": (
        "Your last browser check ran {steps} but had no assert_ step, so it proved nothing: "
        "clicking, filling, reloading and observing never fail."
    ),
    "failed": "Your last browser check failed or was rejected, so the page is not shown to work.",
    "page_errors": "The page threw script errors during your last browser check.",
    "missing_links": "The page links files that do not exist (see resources_missing).",
}
BROWSER_EXAMPLE = (
    "Run run_session_browser_actions again and end the batch with assertions on what the person "
    'should see, for example [{"action": "fill", "role": "textbox", "name": "Title", "value": '
    '"Check one"}, {"action": "click", "role": "button", "name": "Save"}, {"action": '
    '"assert_visible", "role": "listitem", "name": "Check one"}, {"action": "reload"}, '
    '{"action": "assert_visible", "role": "listitem", "name": "Check one"}]. Use the exact role '
    "and accessible name of each thing on your page. Use a name you have not used before."
)


def browser_repair_note(gap: str, steps: str = "") -> str:
    """The repair note for a page whose browser check did not prove it."""
    reason = BROWSER_GAPS[gap].format(steps=steps or "some actions")
    return f"{reason} {BROWSER_EXAMPLE} {REPAIR_NOTE_TAIL}"


REPAIR_NOTE_TAIL = (
    "If you cannot check this work, say so plainly in your answer "
    "instead of claiming it is verified."
)


REPRODUCE_NOTE = (
    "This is a repair, so show the failure before you change anything: run the failing test "
    "(or write a small test that fails for this bug) with run_tests, read what it says, then make "
    "the smallest fix and run it again. If there is no way to run a test here, say so and make "
    "the edit again."
)


def _browser_gap(result: AgentToolResultV1) -> str:
    """The reason a browser result is not proof (``browser_check_proves`` is False for it)."""
    if result.status != "ok":
        return "failed"
    if result.data.get("page_errors"):
        return "page_errors"
    if result.data.get("resources_missing"):
        return "missing_links"
    return "unasserted"


@dataclass(frozen=True)
class TurnCeilings:
    max_steps: int = 40
    max_tools: int = 40
    max_repairs: int = 2
    max_seconds: float = 600.0


@dataclass(frozen=True)
class Decision:
    kind: Literal["finish", "repair", "unverified"]
    message: str = ""


@dataclass
class DoneGate:
    ceilings: TurnCeilings = field(default_factory=TurnCeilings)
    clock: Callable[[], float] = time.monotonic
    edited: bool = False
    #: A Build and preview turn owes a passing browser check even when no tracked edit happened
    #: (the agent may have written its files through a shell command).
    needs_check: bool = False
    verified: bool = False
    tools: int = 0
    repairs: int = 0
    #: Extra instruction for the model while a repair is pending (cleared once tests pass).
    note: str = ""
    #: A repair turn must see the failure before its first edit (set from the workflow's guide).
    must_reproduce: bool = False
    #: A test run failed before any edit, so the repair has a regression to prove against.
    reproduced: bool = False
    #: Times the first edit was turned back for lack of a reproduction (one is enough).
    turned_back: int = 0
    #: Why the latest browser check did not prove the page ("" when none ran or it proved it).
    browser_gap: str = ""
    browser_steps: str = ""

    def __post_init__(self) -> None:
        self._started = self.clock()

    def observe(self, tool: str, result: AgentToolResultV1) -> None:
        """Record a finished tool call (replays included: the state is rebuilt the same way)."""
        self.tools += 1
        if result.error_code == "reproduce_first":
            self.turned_back += 1
        elif tool in VERIFY_TOOLS and not self.edited and result.tests is not None:
            self.reproduced = self.reproduced or result.tests.failed > 0
        if tool in EDIT_TOOLS and result.status == "ok":
            self.edited, self.verified = True, False
        elif tool == BROWSER_CHECK_TOOL:
            # The latest check decides: a failed or empty one revokes an earlier pass.
            if browser_check_proves(result):
                self.verified, self.note, self.browser_gap = True, "", ""
            else:
                self.verified = False
                self.browser_gap = _browser_gap(result)
                actions = result.data.get("browser_actions") or []
                self.browser_steps = ", ".join(str(a) for a in actions[:8])
        elif tool in MAY_CHANGE_FILES and result.status in {"ok", "partial"}:
            # A shell command may have rewritten the page or its data: any earlier proof is stale.
            self.verified = False
        elif tool in VERIFY_TOOLS and result.status == "ok":
            tests = result.tests
            if tests is not None and tests.failed == 0 and tests.passed > 0:
                self.verified, self.note = True, ""
            else:
                self.verified = False

    def before_edit(self, tool: str) -> str | None:
        """Text that turns a repair's first edit back until a failing run has been seen, once."""
        if (
            self.must_reproduce
            and tool in EDIT_TOOLS
            and not self.edited
            and not self.reproduced
            and self.turned_back == 0
        ):
            return REPRODUCE_NOTE
        return None

    def ceiling_hit(self, step: int) -> str | None:
        """The name of the ceiling the turn has reached, or None."""
        c = self.ceilings
        if step >= c.max_steps:
            return "turn_step_ceiling"
        if self.tools >= c.max_tools:
            return "turn_tool_ceiling"
        if self.clock() - self._started >= c.max_seconds:
            return "turn_time_ceiling"
        return None

    def at_finish(self) -> Decision:
        """The agent answered without asking for a tool: may the turn end?"""
        if not (self.edited or self.needs_check) or self.verified:
            return Decision("finish")
        if self.repairs < self.ceilings.max_repairs:
            self.repairs += 1
            self.note = (
                browser_repair_note(self.browser_gap, self.browser_steps)
                if self.browser_gap
                else REPAIR_NOTE
            )
            return Decision("repair", self.note)
        return Decision(
            "unverified",
            "The agent finished without a passing test run after its last change. "
            "Treat the result as unverified.",
        )
