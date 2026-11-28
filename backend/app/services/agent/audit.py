"""The audit trail and the kill switches.

The trail is a per-organisation hash chain: each entry names the hash of the one before it, and the
database refuses an entry that does not continue the chain and every change to an old one. An entry
is written in the same transaction as the action it records, so one cannot exist without the other.
Entries carry identifiers and short facts only; never file contents, command output or message text.

A kill switch is a row, global or per organisation. The loop looks at it before every step and every
tool call, so a running session stops at its next step.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.transaction import transaction
from app.models.agent_tables import agent_audit_events, agent_kill_switches

ZERO = "0" * 64
MAX_DETAIL_BYTES = 4096


@dataclass(frozen=True)
class AuditEntry:
    seq: int
    kind: str
    subject: str
    detail: dict[str, Any]
    session_id: UUID | None
    principal_id: UUID | None
    at: datetime
    event_hash: str


@dataclass(frozen=True)
class Verification:
    ok: bool
    checked: int
    #: The first entry whose hash or link is wrong, if any.
    broken_at: int | None = None


def _stamp(at: datetime) -> str:
    return at.astimezone(UTC).isoformat(timespec="microseconds")


def entry_hash(
    prev: str,
    org: UUID,
    seq: int,
    kind: str,
    session_id: UUID | None,
    principal_id: UUID | None,
    subject: str,
    detail: str,
    at: datetime,
) -> str:
    parts = [prev, str(org), str(seq), kind, str(session_id or ""), str(principal_id or "")]
    parts += [subject, detail, _stamp(at)]
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


class AuditLog:
    async def append(
        self,
        s: AsyncSession,
        org: UUID,
        kind: str,
        subject: str,
        detail: dict[str, Any] | None = None,
        *,
        session_id: UUID | None = None,
        principal_id: UUID | None = None,
    ) -> AuditEntry:
        """Add one entry inside the caller's transaction."""
        canonical = json.dumps(detail or {}, sort_keys=True, separators=(",", ":"))
        if len(canonical.encode()) > MAX_DETAIL_BYTES:
            raise ValueError("audit detail is too large")
        await s.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"agent_audit:{org}"},
        )
        last = (
            await s.execute(
                select(agent_audit_events.c.seq, agent_audit_events.c.event_hash)
                .where(agent_audit_events.c.org_id == org)
                .order_by(agent_audit_events.c.seq.desc())
                .limit(1)
            )
        ).first()
        seq, prev = (last.seq + 1, last.event_hash.strip()) if last else (1, ZERO)
        at = datetime.now(UTC)
        digest = entry_hash(prev, org, seq, kind, session_id, principal_id, subject, canonical, at)
        await s.execute(
            agent_audit_events.insert().values(
                org_id=org,
                seq=seq,
                session_id=session_id,
                principal_id=principal_id,
                kind=kind,
                subject=subject[:200],
                detail=canonical,
                prev_hash=prev,
                event_hash=digest,
                at=at,
            )
        )
        return AuditEntry(
            seq, kind, subject[:200], json.loads(canonical), session_id, principal_id, at, digest
        )

    async def read(
        self, s: AsyncSession, org: UUID, after: int = 0, limit: int = 100
    ) -> list[AuditEntry]:
        rows = (
            await s.execute(
                select(agent_audit_events)
                .where(agent_audit_events.c.org_id == org, agent_audit_events.c.seq > after)
                .order_by(agent_audit_events.c.seq)
                .limit(limit)
            )
        ).all()
        return [
            AuditEntry(
                r.seq,
                r.kind,
                r.subject,
                json.loads(r.detail),
                r.session_id,
                r.principal_id,
                r.at,
                r.event_hash.strip(),
            )
            for r in rows
        ]

    async def verify(self, factory: async_sessionmaker[AsyncSession], org: UUID) -> Verification:
        """Recompute every hash and link of the organisation's chain."""
        prev, expected, checked = ZERO, 1, 0
        async with transaction(factory) as s:
            rows = (
                await s.execute(
                    select(agent_audit_events)
                    .where(agent_audit_events.c.org_id == org)
                    .order_by(agent_audit_events.c.seq)
                )
            ).all()
        for r in rows:
            digest = entry_hash(
                prev, org, r.seq, r.kind, r.session_id, r.principal_id, r.subject, r.detail, r.at
            )
            if r.seq != expected or r.prev_hash.strip() != prev or r.event_hash.strip() != digest:
                return Verification(False, checked, r.seq)
            prev, expected, checked = digest, expected + 1, checked + 1
        return Verification(True, checked)


class KillSwitch:
    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self.factory = factory

    @staticmethod
    def scope_of(org: UUID | None) -> str:
        return "global" if org is None else f"org:{org}"

    async def reason(self, org: UUID) -> str | None:
        """Why sessions of this organisation must stop, or None when nothing is engaged."""
        async with transaction(self.factory) as s:
            row = (
                await s.execute(
                    select(agent_kill_switches.c.scope, agent_kill_switches.c.reason).where(
                        agent_kill_switches.c.engaged.is_(True),
                        agent_kill_switches.c.scope.in_(["global", self.scope_of(org)]),
                    )
                )
            ).first()
        return None if row is None else (row.reason or "stopped by an administrator")

    async def set(
        self,
        s: AsyncSession,
        org: UUID | None,
        engaged: bool,
        reason: str,
        by: UUID | None,
        audit: AuditLog | None = None,
    ) -> None:
        """Engage or release a switch (``org`` of None is the global one), recording who and why."""
        scope = self.scope_of(org)
        statement = insert(agent_kill_switches).values(
            scope=scope, engaged=engaged, reason=reason[:500], set_by=by
        )
        await s.execute(
            statement.on_conflict_do_update(
                index_elements=["scope"],
                set_={
                    "engaged": engaged,
                    "reason": reason[:500],
                    "set_by": by,
                    "updated_at": func.clock_timestamp(),
                },
            )
        )
        if audit is not None and org is not None:
            await audit.append(
                s,
                org,
                "kill_switch.engaged" if engaged else "kill_switch.released",
                scope,
                {"reason": reason[:200]},
                principal_id=by,
            )
