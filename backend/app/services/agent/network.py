# ruff: noqa: E501
"""A session's network mode (DE-5): what its dev container may reach. ``off`` is the default and reaches nothing; ``registries`` reaches
package registries and Git hosts through the egress proxy. ``org`` (an organisation's own allowlist) needs a store for that list, which does not
exist yet, so it is refused. Every change is written to the audit log. Only the dev-container sandbox supports modes; any other answers 409.
"""

from uuid import UUID

from app.db.transaction import transaction
from app.domain.errors import InvalidTransition
from app.domain.scope import TenantContext
from app.services.agent.commands import AgentCommands
from app.services.agent.control import FINISHED

MODES = ("off", "registries")


class NetworkUnavailable(Exception):  # noqa: N818
    """The session has no sandbox that can change its network, or the mode is not offered."""


class NetworkService:
    def __init__(self, commands: AgentCommands) -> None:
        self.commands = commands
        self.workspaces = commands.runner.d.workspaces

    async def _handle(self, ctx: TenantContext, session_id: UUID):  # type: ignore[no-untyped-def]
        row = await self.commands._own(ctx, session_id)
        if row.status in FINISHED:
            raise InvalidTransition("this session has ended")
        return await self.workspaces.open(ctx, session_id, row.repository_id, row.snapshot_id)

    async def current(self, ctx: TenantContext, session_id: UUID) -> str:
        workspace = await self._handle(ctx, session_id)
        reader = getattr(self.workspaces.sandbox, "network_mode", None)
        if reader is None:
            raise NetworkUnavailable("this sandbox has no network modes")
        return str(reader(workspace.handle))

    async def switch(self, ctx: TenantContext, session_id: UUID, mode: str) -> str:
        if mode not in MODES:
            raise NetworkUnavailable("that mode is not available")
        workspace = await self._handle(ctx, session_id)
        setter = getattr(self.workspaces.sandbox, "set_network", None)
        if setter is None:
            raise NetworkUnavailable("this sandbox has no network modes")
        before = await self.current(ctx, session_id)
        now = str(await setter(workspace.handle, mode))
        audit = self.commands.runner.d.audit
        if audit is not None and now != before:
            async with transaction(self.commands.factory) as s:
                await audit.append(
                    s,
                    ctx.org_id,
                    "network.mode_changed",
                    now,
                    {"from": before, "to": now},
                    session_id=session_id,
                    principal_id=ctx.principal_id,
                )
        return now
