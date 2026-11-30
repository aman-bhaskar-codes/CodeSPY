# ruff: noqa: E501
"""What runs in a session's dev container, and ending one process of it (the Ports and agent views, DE-1).

Only the dev-container sandbox can say; any other sandbox answers with an empty list. The command line is
what the person typed, cut short, and is shown only to them (the session's owner, with the terminal capability).
"""

from dataclasses import dataclass
from uuid import UUID

from app.db.transaction import transaction
from app.domain.errors import InvalidTransition
from app.domain.scope import TenantContext
from app.services.agent.commands import AgentCommands
from app.services.agent.control import FINISHED

MAX_COMMAND_CHARS = 200
MAX_PROCESSES = 500


@dataclass(frozen=True)
class ProcessInfo:
    pid: int
    ppid: int
    name: str
    command: str


class ProcessService:
    def __init__(self, commands: AgentCommands) -> None:
        self.commands = commands
        self.workspaces = commands.runner.d.workspaces

    async def _handle(self, ctx: TenantContext, session_id: UUID):  # type: ignore[no-untyped-def]
        row = await self.commands._own(ctx, session_id)
        if row.status in FINISHED:
            raise InvalidTransition("this session has ended")
        return await self.workspaces.open(ctx, session_id, row.repository_id, row.snapshot_id)

    async def list(self, ctx: TenantContext, session_id: UUID) -> list[ProcessInfo]:
        workspace = await self._handle(ctx, session_id)
        lister = getattr(self.workspaces.sandbox, "processes", None)
        if lister is None:
            return []
        rows = await lister(workspace.handle)
        return [
            ProcessInfo(
                int(r["pid"]),
                int(r["ppid"]),
                str(r["name"])[:64],
                " ".join(str(a) for a in r["argv"])[:MAX_COMMAND_CHARS],
            )
            for r in rows[:MAX_PROCESSES]
        ]

    async def kill(self, ctx: TenantContext, session_id: UUID, pid: int) -> bool:
        workspace = await self._handle(ctx, session_id)
        killer = getattr(self.workspaces.sandbox, "kill_process", None)
        if killer is None:
            return False
        killed = bool(await killer(workspace.handle, pid))
        audit = self.commands.runner.d.audit
        if killed and audit is not None:
            async with transaction(self.commands.factory) as s:
                await audit.append(
                    s,
                    ctx.org_id,
                    "process.killed",
                    str(pid),
                    {},
                    session_id=session_id,
                    principal_id=ctx.principal_id,
                )
        return killed
