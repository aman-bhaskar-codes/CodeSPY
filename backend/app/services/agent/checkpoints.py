"""Checkpoints of an agent session: where its workspace and its conversation can be taken back to.

The agent makes one after every workspace revision it records (an applied patch, or the files a
command changed). A checkpoint ties together

* the sandbox's own checkpoint reference (content addressed; kept encrypted, since its label may
  name a command),
* the workspace revision it follows, and
* the event sequence of its ``checkpoint.created`` event, which is the conversation boundary.

Ids are ``cp1``, ``cp2``, ... per session. A revision has at most one checkpoint, so running the
loop again after a crash between the revision and its checkpoint finds or completes the checkpoint
and never makes a second. The row and the ``checkpoint.created`` event are written in one
transaction, after the ``workspace.revision`` event of the same revision (that event is written
inside ``WorkspaceService`` and so cannot name a checkpoint that does not exist yet; it keeps
``checkpoint_id`` empty, and ``checkpoint.created`` carries the ``revision`` instead).

A conversation restore appends ``checkpoint.restored``. The model then no longer sees any event
whose sequence is above the checkpoint's boundary and below the restore event (``hidden_ranges``);
nothing is deleted, the log stays complete.
"""

import re
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.contracts.agent_events import AgentEventV1
from app.contracts.workspace import CheckpointRefV1
from app.db.transaction import transaction
from app.domain.errors import ScopeViolation
from app.models.agent_tables import agent_checkpoints, agent_sessions
from app.ports.sandbox import SandboxPort
from app.services.agent.event_log import AgentEventLog
from app.services.agent.journal import JournalCipher
from app.services.workspace.service import OpenWorkspace

_ID = re.compile(r"^cp([1-9][0-9]{0,8})$")


@dataclass(frozen=True)
class StoredCheckpoint:
    id: str
    revision: int
    boundary_seq: int
    turn: int
    ref: CheckpointRefV1


def hidden(seq: int, ranges: list[tuple[int, int]]) -> bool:
    return any(low < seq < high for low, high in ranges)


class CheckpointService:
    def __init__(
        self,
        factory: async_sessionmaker[AsyncSession],
        log: AgentEventLog,
        cipher: JournalCipher,
        sandbox: SandboxPort,
    ) -> None:
        self.factory, self.log, self.cipher, self.sandbox = factory, log, cipher, sandbox

    def _seal(self, ref: CheckpointRefV1, org: UUID, session: UUID, cid: str) -> bytes:
        return self.cipher.encrypt(
            ref.model_dump_json().encode(), org, session, f"checkpoint:{cid}", "ref"
        )

    def _open(self, blob: bytes, org: UUID, session: UUID, cid: str) -> CheckpointRefV1:
        return CheckpointRefV1.model_validate_json(
            self.cipher.decrypt(blob, org, session, f"checkpoint:{cid}", "ref")
        )

    async def _id_of(self, org: UUID, session: UUID, revision: int) -> str | None:
        async with transaction(self.factory) as s:
            number = await s.scalar(
                select(agent_checkpoints.c.cp_number).where(
                    agent_checkpoints.c.org_id == org,
                    agent_checkpoints.c.session_id == session,
                    agent_checkpoints.c.revision == revision,
                )
            )
        return None if number is None else f"cp{number}"

    async def has(self, org: UUID, session: UUID, revision: int) -> bool:
        return await self._id_of(org, session, revision) is not None

    async def ensure(
        self, workspace: OpenWorkspace, revision: int, label: str, turn: int
    ) -> str | None:
        """The checkpoint of this revision, made now if missing (``None`` for revision 0)."""
        if revision < 1:
            return None
        org, session = workspace.ctx.org_id, workspace.session_id
        if (found := await self._id_of(org, session, revision)) is not None:
            return found
        label = label[:256]
        ref = await self.sandbox.checkpoint(workspace.handle, label)
        async with transaction(self.factory) as s:
            await s.scalar(  # serialise with every other writer of this session's events
                select(agent_sessions.c.last_seq)
                .where(agent_sessions.c.org_id == org, agent_sessions.c.id == session)
                .with_for_update()
            )
            number = await s.scalar(
                select(agent_checkpoints.c.cp_number).where(
                    agent_checkpoints.c.org_id == org,
                    agent_checkpoints.c.session_id == session,
                    agent_checkpoints.c.revision == revision,
                )
            )
            if number is not None:  # lost a race with another attempt: keep the first
                return f"cp{number}"
            top = await s.scalar(
                select(agent_checkpoints.c.cp_number)
                .where(agent_checkpoints.c.org_id == org, agent_checkpoints.c.session_id == session)
                .order_by(agent_checkpoints.c.cp_number.desc())
                .limit(1)
            )
            cid = f"cp{(top or 0) + 1}"
            event = await self.log.append(
                s,
                org,
                session,
                "checkpoint.created",
                {"checkpoint_id": cid, "revision": revision, "label": label, "turn": turn},
                turn=turn,
                event_key=f"checkpoint.created.{cid}",
            )
            await s.execute(
                agent_checkpoints.insert().values(
                    org_id=org,
                    session_id=session,
                    cp_number=(top or 0) + 1,
                    revision=revision,
                    boundary_seq=event.seq,
                    turn=turn,
                    ref_ciphertext=self._seal(ref, org, session, cid),
                )
            )
            return cid

    async def get(self, org: UUID, session: UUID, checkpoint_id: str) -> StoredCheckpoint:
        match = _ID.match(checkpoint_id)
        if match is None:
            raise ScopeViolation("checkpoint unavailable")
        async with transaction(self.factory) as s:
            row = (
                await s.execute(
                    select(agent_checkpoints).where(
                        agent_checkpoints.c.org_id == org,
                        agent_checkpoints.c.session_id == session,
                        agent_checkpoints.c.cp_number == int(match.group(1)),
                    )
                )
            ).one_or_none()
        if row is None:
            raise ScopeViolation("checkpoint unavailable")
        return StoredCheckpoint(
            checkpoint_id,
            int(row.revision),
            int(row.boundary_seq),
            int(row.turn),
            self._open(row.ref_ciphertext, org, session, checkpoint_id),
        )

    async def hidden_ranges(
        self, org: UUID, session: UUID, events: list[AgentEventV1]
    ) -> list[tuple[int, int]]:
        """``(boundary, restore_seq)`` per conversation restore; events between them are hidden."""
        restores = [
            e
            for e in events
            if e.type == "checkpoint.restored" and e.payload["restore"] in {"conversation", "both"}
        ]
        if not restores:
            return []
        async with transaction(self.factory) as s:
            rows = (
                await s.execute(
                    select(agent_checkpoints.c.cp_number, agent_checkpoints.c.boundary_seq).where(
                        agent_checkpoints.c.org_id == org, agent_checkpoints.c.session_id == session
                    )
                )
            ).all()
        boundary = {f"cp{r.cp_number}": int(r.boundary_seq) for r in rows}
        return [
            (boundary[e.payload["checkpoint_id"]], e.seq)
            for e in restores
            if e.payload["checkpoint_id"] in boundary
        ]
