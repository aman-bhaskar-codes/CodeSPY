"""Tenant-scoped reads of published binary facts (latest completed run per snapshot)."""

import json
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.analyzers.binary.report import build_binary_report
from app.contracts.binary_facts import (
    BINARY_PARTS,
    BinaryFileFactsV1,
    BinaryFileOverviewV1,
    BinaryFilePageV1,
    BinaryFileSummaryV1,
    BinaryPart,
    BinaryPartPageV1,
    BinarySnapshotSummaryV1,
)
from app.contracts.binary_report import BinaryReportV1
from app.models.phase3_tables import binary_file_facts
from app.models.tables import analysis_runs, source_files
from app.security.authorization import require_repository
from app.services import bundle_reads

t = binary_file_facts


async def _latest_run(s: AsyncSession, org_id: UUID, repository_id: UUID, snapshot_id: UUID) -> Any:
    return await s.scalar(
        select(t.c.run_id)
        .join(
            analysis_runs,
            (analysis_runs.c.org_id == t.c.org_id)
            & (analysis_runs.c.snapshot_id == t.c.snapshot_id)
            & (analysis_runs.c.id == t.c.run_id),
        )
        .where(
            t.c.org_id == org_id,
            t.c.repository_id == repository_id,
            t.c.snapshot_id == snapshot_id,
            analysis_runs.c.status.in_(["completed", "partial"]),
        )
        .order_by(t.c.created_at.desc(), t.c.run_id.desc())
        .limit(1)
    )


def _summary(row: Any) -> BinaryFileSummaryV1:
    return BinaryFileSummaryV1(
        file_id=row[0],
        path=row[1],
        format=row[2],
        architecture=row[3],
        status=row[4],
        facts_sha256=row[5],
        sections=row[6],
        symbols=row[7],
        imports=row[8],
        exports=row[9],
        strings=row[10],
    )


_COLUMNS = (
    t.c.file_id,
    source_files.c.path,
    t.c.format,
    t.c.architecture,
    t.c.status,
    t.c.facts_sha256,
    t.c.section_count,
    t.c.symbol_count,
    t.c.import_count,
    t.c.export_count,
    t.c.string_count,
)


def _joined(columns: tuple[Any, ...]) -> Any:
    return select(*columns).join(
        source_files,
        (source_files.c.org_id == t.c.org_id)
        & (source_files.c.snapshot_id == t.c.snapshot_id)
        & (source_files.c.id == t.c.file_id),
    )


async def summary(
    s: AsyncSession, org_id: UUID, principal: UUID, repository_id: UUID, snapshot_id: UUID
) -> BinarySnapshotSummaryV1 | None:
    await require_repository(s, org_id, principal, repository_id)
    run_id = await _latest_run(s, org_id, repository_id, snapshot_id)
    if run_id is None:
        return None
    rows = (
        await s.execute(
            select(
                t.c.format,
                func.count(),
                func.sum(t.c.section_count),
                func.sum(t.c.symbol_count),
                func.sum(t.c.import_count),
                func.sum(t.c.export_count),
                func.sum(t.c.string_count),
            )
            .where(t.c.org_id == org_id, t.c.snapshot_id == snapshot_id, t.c.run_id == run_id)
            .group_by(t.c.format)
        )
    ).all()
    return BinarySnapshotSummaryV1(
        run_id=run_id,
        snapshot_id=snapshot_id,
        files=sum(r[1] for r in rows),
        formats={r[0]: r[1] for r in rows},
        sections=sum(r[2] for r in rows),
        symbols=sum(r[3] for r in rows),
        imports=sum(r[4] for r in rows),
        exports=sum(r[5] for r in rows),
        strings=sum(r[6] for r in rows),
    )


async def files_page(
    s: AsyncSession,
    org_id: UUID,
    principal: UUID,
    repository_id: UUID,
    snapshot_id: UUID,
    after: str | None,
    limit: int,
) -> BinaryFilePageV1 | None:
    await require_repository(s, org_id, principal, repository_id)
    run_id = await _latest_run(s, org_id, repository_id, snapshot_id)
    if run_id is None:
        return None
    query = (
        _joined(_COLUMNS)
        .where(t.c.org_id == org_id, t.c.snapshot_id == snapshot_id, t.c.run_id == run_id)
        .order_by(source_files.c.path)
        .limit(limit + 1)
    )
    if after:
        query = query.where(source_files.c.path > after)
    rows = (await s.execute(query)).all()
    page = rows[:limit]
    return BinaryFilePageV1(
        run_id=run_id,
        items=tuple(_summary(r) for r in page),
        next_after=page[-1][1] if len(rows) > limit else None,
    )


async def _row(
    s: AsyncSession,
    org_id: UUID,
    principal: UUID,
    repository_id: UUID,
    snapshot_id: UUID,
    file_id: UUID,
) -> tuple[Any, Any] | None:
    await require_repository(s, org_id, principal, repository_id)
    run_id = await _latest_run(s, org_id, repository_id, snapshot_id)
    if run_id is None:
        return None
    row = (
        await s.execute(
            _joined((*_COLUMNS, t.c.facts_json)).where(
                t.c.org_id == org_id,
                t.c.snapshot_id == snapshot_id,
                t.c.run_id == run_id,
                t.c.file_id == file_id,
            )
        )
    ).first()
    return None if row is None else (run_id, row)


async def file_facts(
    s: AsyncSession,
    org_id: UUID,
    principal: UUID,
    repository_id: UUID,
    snapshot_id: UUID,
    file_id: UUID,
) -> BinaryFileFactsV1 | None:
    """The full published facts of one file of the latest run, or none."""
    found = await _row(s, org_id, principal, repository_id, snapshot_id, file_id)
    if found is None:
        return None
    return BinaryFileFactsV1.model_validate_json(json.dumps(found[1][11]))


async def overview(
    s: AsyncSession,
    org_id: UUID,
    principal: UUID,
    repository_id: UUID,
    snapshot_id: UUID,
    file_id: UUID,
) -> BinaryFileOverviewV1 | None:
    found = await _row(s, org_id, principal, repository_id, snapshot_id, file_id)
    if found is None:
        return None
    run_id, row = found
    facts = row[11]
    return BinaryFileOverviewV1(
        run_id=run_id,
        summary=_summary(row),
        size=facts["size"],
        bits=facts["bits"],
        little_endian=facts["little_endian"],
        toolchain=facts["toolchain"],
        counts={part: len(facts.get(part, [])) for part in BINARY_PARTS},
    )


async def part_page(
    s: AsyncSession,
    org_id: UUID,
    principal: UUID,
    repository_id: UUID,
    snapshot_id: UUID,
    file_id: UUID,
    part: BinaryPart,
    offset: int,
    limit: int,
) -> BinaryPartPageV1 | None:
    found = await _row(s, org_id, principal, repository_id, snapshot_id, file_id)
    if found is None:
        return None
    run_id, row = found
    items = row[11].get(part, [])
    chunk = items[offset : offset + limit]
    more = offset + limit < len(items)
    return BinaryPartPageV1(
        run_id=run_id,
        file_id=file_id,
        part=part,
        total=len(items),
        items=tuple(chunk),
        next_offset=offset + limit if more else None,
    )


async def facts(
    s: AsyncSession, org_id: UUID, principal: UUID, repository_id: UUID, snapshot_id: UUID
) -> list[BinaryFileFactsV1]:
    """The full facts of the latest published run, at most 100 files; empty when none."""
    await require_repository(s, org_id, principal, repository_id)
    run_id = await _latest_run(s, org_id, repository_id, snapshot_id)
    if run_id is None:
        return []
    rows = (
        await s.scalars(
            select(t.c.facts_json)
            .where(t.c.org_id == org_id, t.c.snapshot_id == snapshot_id, t.c.run_id == run_id)
            .order_by(t.c.file_id)
            .limit(101)
        )
    ).all()
    return [BinaryFileFactsV1.model_validate_json(json.dumps(r)) for r in rows]


async def report(
    s: AsyncSession, org_id: UUID, principal: UUID, repository_id: UUID, snapshot_id: UUID
) -> BinaryReportV1 | None:
    """The deterministic report over the latest published run (bounded to 100 files)."""
    found = await facts(s, org_id, principal, repository_id, snapshot_id)
    bundles = await bundle_reads.facts(s, org_id, principal, repository_id, snapshot_id)
    return build_binary_report(found, bundles) if found or bundles else None
