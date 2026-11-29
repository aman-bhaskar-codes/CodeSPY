"""Indexes for the knowledge graph's name search (exact and prefix match on a run's nodes).

The stored graph already has indexes by file and by edge endpoint. Search by name needs the lower-cased
name and qualified name, scoped by run. Substring search has no index (``pg_trgm`` is not installed);
it scans one run's nodes, which the query's scope index keeps bounded.
"""

from alembic import op

revision = "0060_kg_indexes"
down_revision = "0059_usage_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX ix_cpg_nodes_name ON public.cpg_nodes "
        "(org_id, snapshot_id, run_id, lower(symbol_name) text_pattern_ops)"
    )
    op.execute(
        "CREATE INDEX ix_cpg_nodes_qualified ON public.cpg_nodes "
        "(org_id, snapshot_id, run_id, lower(qualified_name) text_pattern_ops)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX public.ix_cpg_nodes_qualified")
    op.execute("DROP INDEX public.ix_cpg_nodes_name")
