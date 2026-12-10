"""Tenant-scoped reads of published JavaScript bundle facts (latest completed run per snapshot)."""

import json
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.bundle_facts import BundleFactsV1, BundleListV1, BundleSummaryV1
from app.models.phase3_tables import bundle_file_facts
from app.models.tables import analysis_runs, source_files
from app.security.authorization import require_repository

t = bundle_file_facts


async def _latest_run(
    s: AsyncSession, org_id: UUID, repository_id: UUID, snapshot_id: UUID
) -> UUID | None:
    run: UUID | None = await s.scalar(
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
    return run


async def bundles(
    s: AsyncSession, org_id: UUID, principal: UUID, repository_id: UUID, snapshot_id: UUID
) -> BundleListV1 | None:
    await require_repository(s, org_id, principal, repository_id)
    run_id = await _latest_run(s, org_id, repository_id, snapshot_id)
    if run_id is None:
        return None
    rows = (
        await s.execute(
            select(
                t.c.file_id,
                source_files.c.path,
                t.c.bundler,
                t.c.source_map_kind,
                t.c.minified,
                t.c.truncated,
                t.c.facts_sha256,
                t.c.source_count,
                t.c.host_count,
                t.c.capability_count,
            )
            .join(
                source_files,
                (source_files.c.org_id == t.c.org_id)
                & (source_files.c.snapshot_id == t.c.snapshot_id)
                & (source_files.c.id == t.c.file_id),
            )
            .where(t.c.org_id == org_id, t.c.snapshot_id == snapshot_id, t.c.run_id == run_id)
            .order_by(source_files.c.path)
            .limit(100)
        )
    ).all()
    return BundleListV1(
        run_id=run_id,
        items=tuple(
            BundleSummaryV1(
                file_id=r[0],
                path=r[1],
                bundler=r[2],
                source_map_kind=r[3],
                minified=r[4],
                truncated=r[5],
                facts_sha256=r[6],
                sources=r[7],
                hosts=r[8],
                capabilities=r[9],
            )
            for r in rows
        ),
    )


async def bundle(
    s: AsyncSession,
    org_id: UUID,
    principal: UUID,
    repository_id: UUID,
    snapshot_id: UUID,
    file_id: UUID,
) -> BundleFactsV1 | None:
    await require_repository(s, org_id, principal, repository_id)
    run_id = await _latest_run(s, org_id, repository_id, snapshot_id)
    if run_id is None:
        return None
    raw = await s.scalar(
        select(t.c.facts_json).where(
            t.c.org_id == org_id,
            t.c.snapshot_id == snapshot_id,
            t.c.run_id == run_id,
            t.c.file_id == file_id,
        )
    )
    return None if raw is None else BundleFactsV1.model_validate_json(json.dumps(raw))


async def facts(
    s: AsyncSession, org_id: UUID, principal: UUID, repository_id: UUID, snapshot_id: UUID
) -> list[BundleFactsV1]:
    """The full facts of every bundle of the latest published run, at most 100; empty when none."""
    await require_repository(s, org_id, principal, repository_id)
    run_id = await _latest_run(s, org_id, repository_id, snapshot_id)
    if run_id is None:
        return []
    rows = (
        await s.scalars(
            select(t.c.facts_json)
            .where(t.c.org_id == org_id, t.c.snapshot_id == snapshot_id, t.c.run_id == run_id)
            .order_by(t.c.file_id)
            .limit(100)
        )
    ).all()
    return [BundleFactsV1.model_validate_json(json.dumps(r)) for r in rows]
