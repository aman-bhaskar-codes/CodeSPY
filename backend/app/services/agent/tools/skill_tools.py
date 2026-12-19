"""``load_skill``: read one bundled, pinned skill by name.

Skills are instructions, never authority: loading one adds no tool and no permission. The text is
ours (checked against a pinned digest), not the repository's.
"""

from typing import Annotated

from pydantic import Field

from app.agents.prompts import PromptError
from app.agents.workflow_skills import DIGESTS, load_skill_definition
from app.contracts.agent_tools import AgentToolArgs, AgentToolResultV1
from app.services.agent.tools.base import Tool, ToolContext, fail, succeed


class LoadSkillArgs(AgentToolArgs):
    name: Annotated[str, Field(min_length=1, max_length=64)]


class LoadSkill(Tool):
    name = "load_skill"
    description = (
        "Load one bundled skill (a checked, step-by-step procedure for a kind of task) by name. "
        "Loading changes nothing and grants no new permission."
    )
    args_model = LoadSkillArgs
    timeout_seconds = 5

    async def run(self, ctx: ToolContext, args: LoadSkillArgs) -> AgentToolResultV1:
        if args.name not in DIGESTS:
            return fail("invalid", "unknown_skill", f"No skill named {args.name!r}.")
        try:
            skill = load_skill_definition(args.name)
        except PromptError:
            return fail(
                "unavailable", "skill_unavailable", "That skill failed its integrity check."
            )
        verify = ("\nVerify with: " + "; ".join(skill.verify)) if skill.verify else ""
        return succeed(skill.body + verify, summary=f"skill {skill.name}", redact_content=False)
