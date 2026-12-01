"""The usage ledger writer (BIZ-0).

Every method writes inside the caller's open session, so the row commits or rolls back with the work
it describes, and each uses ``INSERT ... ON CONFLICT DO NOTHING`` on ``(org, source, source_id,
meter)``: a replay writes nothing. Each returns how many rows were new. Nothing updates or deletes.
"""

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.agent_tables import usage_events

logger = logging.getLogger(__name__)

TOKEN_METERS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")


@dataclass(frozen=True)
class UsageWho:
    org_id: UUID
    principal_id: UUID | None = None
    repository_id: UUID | None = None
    session_id: UUID | None = None


class UsageRecorder:
    async def _write(
        self,
        s: AsyncSession,
        who: UsageWho,
        source: str,
        source_id: str,
        rows: Iterable[tuple[str, int, str, int]],
        *,
        model_id: str | None = None,
        profile: str | None = None,
    ) -> int:
        """``rows`` are (meter, quantity, unit, cost); zero-quantity meters are not written."""
        values = [
            {
                "id": uuid4(),
                "org_id": who.org_id,
                "principal_id": who.principal_id,
                "repository_id": who.repository_id,
                "session_id": who.session_id,
                "source": source,
                "source_id": source_id,
                "meter": meter,
                "quantity": quantity,
                "unit": unit,
                "cost_micros": cost,
                "model_id": model_id,
                "profile": profile,
            }
            for meter, quantity, unit, cost in rows
            if quantity > 0
        ]
        if not values:
            return 0
        try:
            async with s.begin_nested():  # a failed write must not poison the caller's transaction
                result = await s.execute(
                    insert(usage_events)
                    .values(values)
                    .on_conflict_do_nothing(
                        index_elements=["org_id", "source", "source_id", "meter"]
                    )
                    .returning(usage_events.c.id)
                )
                return len(result.all())
        except (ProgrammingError, OperationalError) as error:
            # Only the schema older than the ledger (code ahead of its migration) is forgiven.
            text = str(error.orig)
            if "usage_events" not in text or not (
                "does not exist" in text or "no such table" in text
            ):
                raise
            logger.error("the usage ledger table is missing: run the migrations")
            return 0

    async def record_model(
        self,
        s: AsyncSession,
        who: UsageWho,
        *,
        source: str,
        source_id: str,
        input_tokens: int,
        output_tokens: int,
        cache_read_tokens: int = 0,
        cache_write_tokens: int = 0,
        cost_micros: int = 0,
        model_id: str | None = None,
        profile: str | None = None,
    ) -> int:
        """Token meters of one model call. The call's whole cost rides on the first row written (the
        input meter), so a sum over cost is the call's cost, not a multiple of it."""
        quantities = (input_tokens, output_tokens, cache_read_tokens, cache_write_tokens)
        rows: list[tuple[str, int, str, int]] = []
        carried = False
        for meter, quantity in zip(TOKEN_METERS, quantities, strict=True):
            if quantity <= 0:
                continue
            rows.append((meter, quantity, "tokens", 0 if carried else cost_micros))
            carried = True
        return await self._write(
            s, who, source, source_id, rows, model_id=model_id, profile=profile
        )

    async def record_sandbox(
        self, s: AsyncSession, who: UsageWho, *, source_id: str, vcpu_seconds: int, gb_seconds: int
    ) -> int:
        return await self._write(
            s,
            who,
            "agent_sandbox",
            source_id,
            [
                ("vcpu_seconds", vcpu_seconds, "seconds", 0),
                ("gb_seconds", gb_seconds, "gb_seconds", 0),
            ],
        )

    async def record_terminal(
        self, s: AsyncSession, who: UsageWho, *, source_id: str, seconds: int
    ) -> int:
        return await self._write(
            s, who, "agent_terminal", source_id, [("seconds", seconds, "seconds", 0)]
        )

    async def record_job(self, s: AsyncSession, who: UsageWho, *, job_id: str, kind: str) -> int:
        return await self._write(s, who, "analysis_job", job_id, [(kind, 1, "jobs", 0)])

    async def record_embedding(
        self, s: AsyncSession, who: UsageWho, *, source_id: str, tokens: int, cost_micros: int
    ) -> int:
        return await self._write(
            s, who, "embedding", source_id, [("input_tokens", tokens, "tokens", cost_micros)]
        )
