"""Where a session's VS Code server can be reached (the port the gateway asks, adapters answer)."""

from dataclasses import dataclass, field
from typing import Protocol
from uuid import UUID

from app.domain.scope import TenantContext


@dataclass(frozen=True)
class RemoteTarget:
    """Where the session's server listens: ``host``/``port``, or a Unix socket path in ``uds``."""

    host: str = ""
    port: int = 0
    token: str = field(default="", repr=False)
    uds: str | None = None


class RemoteTargets(Protocol):
    async def resolve(self, ctx: TenantContext, session_id: UUID) -> RemoteTarget | None: ...


class NoRemoteTargets:
    """No dev environment is available (the default until one is wired)."""

    async def resolve(self, ctx: TenantContext, session_id: UUID) -> RemoteTarget | None:
        return None
