# ruff: noqa: E501
"""SQL over a published run's stored graph. Every statement is scoped by organisation, snapshot and run,
with bound parameters only."""

from uuid import UUID

from app.domain.scope import RunRef
from app.models.phase3_tables import ast_file_facts, precise_edges, structural_reports
from app.models.tables import analysis_runs, cpg_edges, cpg_nodes, source_files
from app.repositories.structural_repository import published_reports
from app.services.knowledge_graph.projection import RawEdge, RawNode
from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

MAX_LOAD_NODES = 50_000
MAX_LOAD_EDGES = 200_000
#: Files a facts-built graph may hold. Measured at about 140 MB of memory per 1,000 files (docs/acceptance/knowledge-graph-scale.md).
MAX_LOAD_FILES = 20_000


class GraphTooLargeError(Exception):
    """The run's stored graph is larger than one query may load."""


async def latest_published_run(
    s: AsyncSession, org_id: UUID, repository_id: UUID, snapshot_id: UUID
) -> UUID | None:
    return await s.scalar(
        published_reports()
        .with_only_columns(structural_reports.c.run_id)
        .where(
            structural_reports.c.org_id == org_id,
            structural_reports.c.repository_id == repository_id,
            structural_reports.c.snapshot_id == snapshot_id,
        )
        .order_by(structural_reports.c.created_at.desc(), structural_reports.c.run_id.desc())
        .limit(1)
    )


def _scope(table, ref: RunRef):  # type: ignore[no-untyped-def]
    return (
        table.c.org_id == ref.org_id,
        table.c.snapshot_id == ref.snapshot_id,
        table.c.run_id == ref.run_id,
    )


async def load(s: AsyncSession, ref: RunRef) -> tuple[list[RawNode], list[RawEdge]]:
    node_rows = (
        await s.execute(
            select(
                cpg_nodes.c.local_id,
                cpg_nodes.c.file_id,
                source_files.c.path,
                source_files.c.language,
                cpg_nodes.c.node_kind,
                cpg_nodes.c.symbol_name,
                cpg_nodes.c.qualified_name,
                cpg_nodes.c.start_byte,
                cpg_nodes.c.end_byte,
                cpg_nodes.c.start_line,
                cpg_nodes.c.end_line,
                cpg_nodes.c.start_col,
                cpg_nodes.c.end_col,
                cpg_nodes.c.attributes,
            )
            .join(
                source_files,
                (source_files.c.org_id == cpg_nodes.c.org_id)
                & (source_files.c.snapshot_id == cpg_nodes.c.snapshot_id)
                & (source_files.c.id == cpg_nodes.c.file_id),
            )
            .where(*_scope(cpg_nodes, ref))
            .order_by(cpg_nodes.c.local_id)
            .limit(MAX_LOAD_NODES + 1)
        )
    ).all()
    if len(node_rows) > MAX_LOAD_NODES:
        raise GraphTooLargeError("nodes")
    edge_rows = (
        await s.execute(
            select(
                cpg_edges.c.source_local_id,
                cpg_edges.c.target_local_id,
                cpg_edges.c.edge_kind,
                cpg_edges.c.support_evidence_id,
            )
            .where(*_scope(cpg_edges, ref))
            .order_by(cpg_edges.c.id)
            .limit(MAX_LOAD_EDGES + 1)
        )
    ).all()
    if len(edge_rows) > MAX_LOAD_EDGES:
        raise GraphTooLargeError("edges")
    return [RawNode(*r) for r in node_rows], [RawEdge(*r) for r in edge_rows]


async def search(
    s: AsyncSession, ref: RunRef, text_: str, kinds: list[str], limit: int
) -> list[RawNode]:
    """Declarations by name: exact, then prefix, then contains, then path. Ranked in the database."""
    needle = text_.strip().lower()
    like_prefix = needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    like_any = "%" + like_prefix
    name = func.lower(cpg_nodes.c.symbol_name)
    qualified = func.lower(cpg_nodes.c.qualified_name)
    rank = case(
        (name == needle, 0),
        (name.like(like_prefix, escape="\\"), 1),
        (name.like(like_any, escape="\\"), 2),
        (qualified.like(like_any, escape="\\"), 3),
        else_=4,
    )
    path_match = func.lower(source_files.c.path).like(like_any, escape="\\")
    query = (
        select(
            cpg_nodes.c.local_id,
            cpg_nodes.c.file_id,
            source_files.c.path,
            source_files.c.language,
            cpg_nodes.c.node_kind,
            cpg_nodes.c.symbol_name,
            cpg_nodes.c.qualified_name,
            cpg_nodes.c.start_byte,
            cpg_nodes.c.end_byte,
            cpg_nodes.c.start_line,
            cpg_nodes.c.end_line,
            cpg_nodes.c.start_col,
            cpg_nodes.c.end_col,
            cpg_nodes.c.attributes,
        )
        .join(
            source_files,
            (source_files.c.org_id == cpg_nodes.c.org_id)
            & (source_files.c.snapshot_id == cpg_nodes.c.snapshot_id)
            & (source_files.c.id == cpg_nodes.c.file_id),
        )
        .where(
            *_scope(cpg_nodes, ref),
            cpg_nodes.c.node_kind.in_(kinds or ["module", "class", "function", "method"]),
            (rank < 4) | path_match,
        )
        .order_by(rank, source_files.c.path, cpg_nodes.c.start_byte)
        .limit(limit)
    )
    return [RawNode(*r) for r in (await s.execute(query)).all()]


async def load_facts(
    s: AsyncSession, org_id: UUID, repository_id: UUID, snapshot_id: UUID
) -> tuple[UUID | None, list[object], list[str]]:
    """The newest stored facts of every file of a snapshot (across shards), the newest run id, and the
    snapshot's file paths."""
    rows = (
        await s.execute(
            select(ast_file_facts.c.file_id, ast_file_facts.c.facts_json, ast_file_facts.c.run_id)
            .join(
                analysis_runs,
                (analysis_runs.c.org_id == ast_file_facts.c.org_id)
                & (analysis_runs.c.snapshot_id == ast_file_facts.c.snapshot_id)
                & (analysis_runs.c.id == ast_file_facts.c.run_id),
            )
            .where(
                ast_file_facts.c.org_id == org_id,
                ast_file_facts.c.repository_id == repository_id,
                ast_file_facts.c.snapshot_id == snapshot_id,
                analysis_runs.c.status.in_(["completed", "partial"]),
            )
            .order_by(ast_file_facts.c.created_at.desc(), ast_file_facts.c.run_id.desc())
            .limit(MAX_LOAD_FILES * 3 + 1)
        )
    ).all()
    if len(rows) > MAX_LOAD_FILES * 3:
        raise GraphTooLargeError("files")
    newest: UUID | None = rows[0].run_id if rows else None
    seen: set[UUID] = set()
    docs: list[object] = []
    for row in rows:
        if row.file_id in seen:
            continue
        seen.add(row.file_id)
        docs.append(row.facts_json)
        if len(docs) > MAX_LOAD_FILES:
            raise GraphTooLargeError("files")
    paths = list(
        (
            await s.scalars(
                select(source_files.c.path).where(
                    source_files.c.org_id == org_id, source_files.c.snapshot_id == snapshot_id
                )
            )
        ).all()
    )
    return newest, docs, paths


MAX_PRECISE_ROWS = 8


async def save_precise(
    s: AsyncSession,
    org_id: UUID,
    repository_id: UUID,
    snapshot_id: UUID,
    tool: str,
    tool_version: str,
    index_sha256: str,
    edges: list[dict[str, object]],
) -> bool:
    """Store one index's precise edges once; the same index again is a no-op. Returns whether a row was written."""
    result = await s.execute(
        pg_insert(precise_edges)
        .values(
            org_id=org_id,
            repository_id=repository_id,
            snapshot_id=snapshot_id,
            tool=tool,
            tool_version=tool_version,
            index_sha256=index_sha256,
            edge_count=len(edges),
            edges_json=edges,
        )
        .on_conflict_do_nothing(constraint="uq_precise_index")
    )
    return bool(result.rowcount)  # type: ignore[attr-defined]


async def load_precise(s: AsyncSession, org_id: UUID, snapshot_id: UUID) -> list[object]:
    """The newest stored edges of each tool for a snapshot (a bounded number of rows)."""
    rows = (
        await s.execute(
            select(precise_edges.c.tool, precise_edges.c.edges_json)
            .where(precise_edges.c.org_id == org_id, precise_edges.c.snapshot_id == snapshot_id)
            .order_by(precise_edges.c.created_at.desc(), precise_edges.c.id.desc())
            .limit(MAX_PRECISE_ROWS)
        )
    ).all()
    seen: set[str] = set()
    docs: list[object] = []
    for row in rows:
        if row.tool not in seen:
            seen.add(row.tool)
            docs.append(row.edges_json)
    return docs
