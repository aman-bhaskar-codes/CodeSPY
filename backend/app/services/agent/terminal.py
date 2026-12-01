"""A person's own terminal in their session's sandbox.

The person types; nothing is run on their behalf and nothing needs approval, but the shell lives
in the same sandbox as the agent's commands (no network, no host access) and only in a session
they own that has not ended. Output is passed through and never stored. Opening and closing are
events of the session, and files the shell changed are recorded as one revision by the person
when it ends, so the agent and the editor see them as the person's changes.
"""

import contextlib
import time
from dataclasses import dataclass, field
from uuid import UUID, uuid4

from app.contracts.workspace import TerminalSpecV1
from app.db.transaction import transaction
from app.domain.errors import DuplicateConflict, InvalidTransition
from app.domain.scope import TenantContext
from app.ports.sandbox import SandboxError, TerminalPort
from app.services.agent.commands import AgentCommands
from app.services.agent.control import FINISHED
from app.services.usage import UsageWho
from app.services.workspace.service import OpenWorkspace

MAX_TERMINALS_PER_SESSION = 2
MAX_TERMINALS_PER_PRINCIPAL = 4


class TerminalRefused(Exception):  # noqa: N818
    """A refusal with a stable code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass
class OpenTerminal:
    id: str
    terminal: TerminalPort
    _service: "TerminalService"
    _ctx: TenantContext
    _session_id: UUID
    _workspace: OpenWorkspace
    _done: bool = False
    _started: float = field(default_factory=time.monotonic)

    async def finish(self) -> None:
        """End the shell if it still runs, record what it changed and say it closed. Safe twice."""
        if self._done:
            return
        self._done = True
        await self._service._finish(self)


class TerminalService:
    def __init__(self, commands: AgentCommands) -> None:
        self.commands = commands
        self.workspaces = commands.runner.d.workspaces
        self._by_session: dict[UUID, int] = {}
        self._by_principal: dict[UUID, int] = {}

    async def open(
        self, ctx: TenantContext, session_id: UUID, spec: TerminalSpecV1
    ) -> OpenTerminal:
        row = await self.commands._own(ctx, session_id)
        if row.status in FINISHED:
            raise InvalidTransition("this session has ended")
        limits = self.commands.runner.d.limits
        if limits is not None:
            await limits.take(ctx.org_id, ctx.principal_id, "terminal", limits.limits.terminal)
        kill = self.commands.runner.d.kill
        if kill is not None and await kill.reason(ctx.org_id) is not None:
            raise TerminalRefused("kill_switch_engaged")
        if (
            self._by_session.get(session_id, 0) >= MAX_TERMINALS_PER_SESSION
            or self._by_principal.get(ctx.principal_id, 0) >= MAX_TERMINALS_PER_PRINCIPAL
        ):
            raise TerminalRefused("too_many_terminals")
        # Count first: two simultaneous opens must not both pass the check above.
        self._by_session[session_id] = self._by_session.get(session_id, 0) + 1
        self._by_principal[ctx.principal_id] = self._by_principal.get(ctx.principal_id, 0) + 1
        try:
            workspace = await self.workspaces.open(
                ctx, session_id, row.repository_id, row.snapshot_id
            )
            terminal = await self.workspaces.sandbox.open_terminal(workspace.handle, spec)
        except BaseException:
            self._release(ctx, session_id)
            raise
        terminal_id = "t" + uuid4().hex[:12]
        opened = OpenTerminal(terminal_id, terminal, self, ctx, session_id, workspace)
        try:
            await self._emit(
                ctx,
                session_id,
                "terminal.opened",
                {"terminal_id": terminal_id, "owner": "user"},
                terminal_id,
            )
        except BaseException:
            await opened.finish()
            raise
        return opened

    def _release(self, ctx: TenantContext, session_id: UUID) -> None:
        for table, key in ((self._by_session, session_id), (self._by_principal, ctx.principal_id)):
            table[key] = table.get(key, 1) - 1
            if table[key] <= 0:
                del table[key]

    async def _emit(
        self,
        ctx: TenantContext,
        session_id: UUID,
        kind: str,
        payload: dict[str, object],
        terminal_id: str,
    ) -> None:
        with contextlib.suppress(DuplicateConflict):
            async with transaction(self.commands.factory) as s:
                await self.commands.log.append(
                    s, ctx.org_id, session_id, kind, payload, event_key=f"{kind}.{terminal_id}"
                )
                audit = self.commands.runner.d.audit
                if audit is not None:
                    await audit.append(
                        s,
                        ctx.org_id,
                        kind,
                        terminal_id,
                        {k: v for k, v in payload.items() if k != "terminal_id"},
                        session_id=session_id,
                        principal_id=ctx.principal_id,
                    )

    async def _meter(self, opened: OpenTerminal) -> None:
        """Record how long the terminal was open (metering never makes closing fail)."""
        limits = self.commands.runner.d.limits
        if limits is None or limits.usage is None:
            return
        who = UsageWho(opened._ctx.org_id, opened._ctx.principal_id, None, opened._session_id)
        seconds = max(1, round(time.monotonic() - opened._started))
        with contextlib.suppress(Exception):
            async with transaction(self.commands.factory) as s:
                await limits.usage.record_terminal(
                    s, who, source_id=f"{opened._session_id}:{opened.id}", seconds=seconds
                )

    async def _finish(self, opened: OpenTerminal) -> None:
        ctx, session_id = opened._ctx, opened._session_id
        try:
            await opened.terminal.close()
            with contextlib.suppress(SandboxError):
                await self.workspaces.sync(opened._workspace, author="user")
            await self._emit(
                ctx,
                session_id,
                "terminal.closed",
                {
                    "terminal_id": opened.id,
                    "owner": "user",
                    **(
                        {"exit_code": opened.terminal.exit_code}
                        if opened.terminal.exit_code is not None
                        else {}
                    ),
                },
                opened.id,
            )
        finally:
            self._release(ctx, session_id)
            await self._meter(opened)
