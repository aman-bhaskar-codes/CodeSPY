"""``delegate_explore``: ask a subagent to search the repository and report back."""

from typing import Annotated, Any, ClassVar

from pydantic import Field

from app.contracts.agent_events import ToolClass
from app.contracts.agent_tools import AgentToolArgs, AgentToolResultV1
from app.services.agent.tools.base import Tool, ToolContext, fail, succeed


class DelegateExploreArgs(AgentToolArgs):
    question: Annotated[str, Field(min_length=5, max_length=2000)]


class DelegateExplore(Tool):
    name: ClassVar[str] = "delegate_explore"
    description: ClassVar[str] = (
        "Hand a question about the repository to an explorer that reads and searches on its own "
        "and reports back in a few paragraphs, without filling your context. Use it for open "
        "questions that need many reads ('where is login handled and what calls it?'). It cannot "
        "change anything, and what it reports is a summary: read the files yourself before "
        "editing them."
    )
    args_model: ClassVar[type[AgentToolArgs]] = DelegateExploreArgs
    tool_class: ClassVar[ToolClass] = "read"
    timeout_seconds: ClassVar[int] = 120

    async def run(self, ctx: ToolContext, args: Any) -> AgentToolResultV1:
        if ctx.explore is None:
            return fail("unavailable", "no_explorer", "Exploring is not available in this session.")
        found = await ctx.explore(args.question)
        return succeed(
            found.report,
            summary=f"Explored in {found.steps} steps"
            + ("" if found.finished else " (out of steps)"),
            partial=not found.finished,
            data={
                "steps": found.steps,
                "input_tokens": found.input_tokens,
                "output_tokens": found.output_tokens,
                "cost_micros": found.cost_micros,
            },
        )
