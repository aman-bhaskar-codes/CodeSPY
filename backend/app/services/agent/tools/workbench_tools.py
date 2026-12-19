"""``workbench_action``: show the person what the agent is doing in their editor.

The tool changes nothing. It checks the request and returns a short confirmation; the browser's
built-in extension reads the completed call and opens the file, terminal, diff or preview. Real
effects (edits, commands, previews) stay in their own tools and their own approvals. The tool is
offered only while the session is handed over ("Agent drives").
"""

from typing import Annotated, Literal

from pydantic import Field

from app.contracts.agent_tools import AgentToolArgs, AgentToolResultV1
from app.ports.sandbox import PathRejected, normalize_workspace_path
from app.services.agent.tools.base import Tool, ToolContext, fail, succeed
from app.services.agent.tools.text import is_sensitive

Action = Literal[
    "open_file", "reveal_range", "show_diff", "show_terminal", "show_preview", "show_problems"
]
NEEDS_PATH = {"open_file", "reveal_range", "show_diff"}


class WorkbenchActionArgs(AgentToolArgs):
    action: Action
    path: Annotated[str, Field(max_length=512)] | None = None
    start_line: Annotated[int, Field(ge=1, le=10_000_000)] | None = None
    end_line: Annotated[int, Field(ge=1, le=10_000_000)] | None = None
    port: Annotated[int, Field(ge=1024, le=65535)] | None = None


class WorkbenchAction(Tool):
    name = "workbench_action"
    description = (
        "Show something in the person's editor while you work: open a file, reveal a line range, "
        "show a file's diff, focus the terminal, open the live preview, or show Problems. "
        "It changes nothing; use it so the person can follow what you do."
    )
    args_model = WorkbenchActionArgs
    timeout_seconds = 5

    async def run(self, ctx: ToolContext, args: WorkbenchActionArgs) -> AgentToolResultV1:
        path = None
        if args.action in NEEDS_PATH:
            if args.path is None:
                return fail("invalid", "path_required", f"{args.action} needs a path.")
            try:
                path = normalize_workspace_path(args.path)
            except PathRejected:
                return fail("invalid", "path_rejected", "The path must be inside the workspace.")
            if is_sensitive(path):
                return fail("denied", "path_sensitive", "That file cannot be shown.")
        if args.action == "reveal_range" and (
            args.start_line is None
            or (args.end_line is not None and args.end_line < args.start_line)
        ):
            return fail("invalid", "range_invalid", "reveal_range needs a valid line range.")
        if args.action == "show_preview" and args.port is None:
            return fail("invalid", "port_required", "show_preview needs the preview port.")
        target = f" {path}" if path else ""
        return succeed(
            f"Showing {args.action}{target} in the editor.",
            summary=f"{args.action}{target}",
        )
