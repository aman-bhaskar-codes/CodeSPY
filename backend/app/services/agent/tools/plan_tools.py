"""The plan tool: how the model, in plan mode, puts a plan in front of the person.

The runner handles this call itself (it parks on the person's answer and may switch the session to
act mode), so ``run`` is never reached by the loop.
"""

from typing import Annotated, ClassVar

from pydantic import Field

from app.contracts.agent_events import ToolClass
from app.contracts.agent_tools import AgentToolArgs, AgentToolResultV1
from app.services.agent.tools.base import Tool, ToolContext, fail

MAX_STEPS = 20


class PlanStepArgs(AgentToolArgs):
    title: Annotated[str, Field(min_length=1, max_length=200)]


class ProposePlanArgs(AgentToolArgs):
    steps: Annotated[list[PlanStepArgs], Field(min_length=1, max_length=MAX_STEPS)]
    summary: Annotated[str, Field(max_length=2000)] | None = None


class ProposePlan(Tool):
    name = "propose_plan"
    description = (
        "Propose a plan of concrete steps for the person to approve. Available only in plan mode. "
        "When the person approves, the session switches to act mode and you may change files and "
        "run commands; if they reject it, do not act and ask what they want."
    )
    args_model = ProposePlanArgs
    # The protocol's tool classes (read, edit, exec, git, network, mcp, re) have none for planning.
    # "read" is the closest: the call changes nothing in the workspace. It is the class shown on
    # the tool.call.proposed event. The policy decides on its own class, "plan", so a plan is never
    # allowed without the person's answer.
    tool_class: ClassVar[ToolClass] = "read"

    async def run(self, ctx: ToolContext, args: ProposePlanArgs) -> AgentToolResultV1:
        return fail("unavailable", "handled_by_runner", "The runner puts the plan to the person.")
