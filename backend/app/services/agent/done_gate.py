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
#: A page has no test runner: a browser check whose assertions all held is its proof.
BROWSER_CHECK_TOOL = "run_session_browser_actions"

REPAIR_NOTE = (
    "You changed files in this turn but no test run has passed since your last change. Before you "
    "finish, run the tests with run_tests and fix any failure. For a web page, check it in the "
    "browser with run_session_browser_actions instead. If you cannot test or check this work, say "
    "so plainly in your answer instead of claiming it is verified."
)


@dataclass(frozen=True)
class TurnCeilings:
    max_steps: int = 25
    max_tools: int = 30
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

    def __post_init__(self) -> None:
        self._started = self.clock()

    def observe(self, tool: str, result: AgentToolResultV1) -> None:
        """Record a finished tool call (replays included: the state is rebuilt the same way)."""
        self.tools += 1
        if tool in EDIT_TOOLS and result.status == "ok":
            self.edited, self.verified = True, False
        elif tool == BROWSER_CHECK_TOOL and result.status == "ok":
            self.verified, self.note = True, ""
        elif tool == VERIFY_TOOL and result.status == "ok":
            tests = result.tests
            if tests is not None and tests.failed == 0 and tests.passed > 0:
                self.verified, self.note = True, ""
            else:
                self.verified = False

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
            self.note = REPAIR_NOTE
            return Decision("repair", REPAIR_NOTE)
        return Decision(
            "unverified",
            "The agent finished without a passing test run after its last change. "
            "Treat the result as unverified.",
        )
