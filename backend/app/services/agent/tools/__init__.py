"""The agent's read-only tools. ``read_tools()`` is the set offered in plan mode."""

from app.services.agent.tools.base import Tool
from app.services.agent.tools.binary_tools import binary_tools
from app.services.agent.tools.claim_tools import CiteClaim
from app.services.agent.tools.edit_tools import ApplyPatch, CreateFile, DeletePath, MovePath
from app.services.agent.tools.exec_tools import RunCommand, RunTests
from app.services.agent.tools.explore_tools import DelegateExplore
from app.services.agent.tools.git_tools import GitDiff, GitStatus
from app.services.agent.tools.kg_tools import graph_tools
from app.services.agent.tools.plan_tools import ProposePlan
from app.services.agent.tools.registry import ToolRegistry
from app.services.agent.tools.search_tools import FindSymbol, SearchSemantic
from app.services.agent.tools.skill_tools import LoadSkill
from app.services.agent.tools.workspace_tools import Glob, Grep, ListDir, ReadFile
from app.services.agent.workflow_shadow import WorkflowRoute


def read_tools() -> ToolRegistry:
    """list_dir, read_file, glob, grep, find_symbol, search_semantic, git_status, git_diff.

    These are also what the explorer subagent may use; it is not offered ``delegate_explore``.
    """
    return ToolRegistry(
        [
            ListDir(),
            ReadFile(),
            Glob(),
            Grep(),
            FindSymbol(),
            SearchSemantic(),
            GitStatus(),
            GitDiff(),
        ]
    )


def main_agent_reads() -> list[Tool]:
    """The read tools the main agent has: the explorer's tools and the way to start an explorer."""
    return [*read_tools().tools(), DelegateExplore(), LoadSkill(), CiteClaim()]


def edit_tools() -> ToolRegistry:
    """apply_patch, create_file, delete_path, move_path."""
    return ToolRegistry([ApplyPatch(), CreateFile(), DeletePath(), MovePath()])


def exec_tools() -> ToolRegistry:
    """run_command, run_tests."""
    return ToolRegistry([RunCommand(), RunTests()])


def tools_for_mode(
    mode: str, *, graph: bool = False, binary: bool = False, workflow: WorkflowRoute | None = None
) -> ToolRegistry:
    """Plan mode: the read tools and ``propose_plan``. Act mode: read, edit and exec tools.

    With ``graph``, the knowledge graph tools (all read class) are offered in both modes; with
    ``binary``, the binary fact tools (read class too).
    """
    if workflow in ("clarify", "preview_check"):
        return ToolRegistry([])
    reads = [
        *main_agent_reads(),
        *(graph_tools() if graph else []),
        *(binary_tools() if binary else []),
    ]
    if workflow in ("evidence_lookup", "reverse_engineer"):
        return ToolRegistry(reads)
    if mode == "act":
        return ToolRegistry([*reads, *edit_tools().tools(), *exec_tools().tools()])
    return ToolRegistry([*reads, ProposePlan()])
