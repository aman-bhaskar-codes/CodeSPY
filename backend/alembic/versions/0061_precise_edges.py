# ruff: noqa: E501
"""Precise call and reference edges from a SCIP index, stored per snapshot (KG-3).

The edges are computed where the sources are (the analysis tier), so the graph service can apply them without
the sources. A row is written once and never changed: ``unique (org, snapshot, tool, index_sha256)`` and a trigger
refuses UPDATE and DELETE. The API and worker roles hold INSERT and SELECT only.
"""

from alembic import op

revision = "0061_precise_edges"
down_revision = "0060_kg_indexes"
branch_labels = None
depends_on = None

UP = r"""
SET LOCAL lock_timeout='5s';

CREATE TABLE public.precise_edges (
 org_id uuid NOT NULL,id uuid NOT NULL DEFAULT gen_random_uuid(),
 repository_id uuid NOT NULL,snapshot_id uuid NOT NULL,
 tool text NOT NULL,tool_version text NOT NULL,index_sha256 text NOT NULL,
 edge_count integer NOT NULL,edges_json jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(org_id,id),
 CONSTRAINT fk_precise_snapshot FOREIGN KEY(org_id,repository_id,snapshot_id)
  REFERENCES public.source_snapshots(org_id,repository_id,id),
 CONSTRAINT uq_precise_index UNIQUE(org_id,snapshot_id,tool,index_sha256),
 CHECK(tool ~ '^[a-z0-9-]{1,64}$'),
 CHECK(octet_length(tool_version)<=64),
 CHECK(index_sha256 ~ '^[0-9a-f]{64}$'),
 CHECK(edge_count BETWEEN 0 AND 50000),
 CHECK(jsonb_typeof(edges_json)='array' AND jsonb_array_length(edges_json)=edge_count),
 CHECK(octet_length(edges_json::text)<=33554432)
);
CREATE INDEX ix_precise_snapshot ON public.precise_edges(org_id,snapshot_id,created_at);
CREATE TRIGGER guard_precise_immutable BEFORE UPDATE OR DELETE ON public.precise_edges
 FOR EACH ROW EXECUTE FUNCTION public.codespy_reject_mutation();

DO $$ BEGIN
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='p2_api') THEN
  GRANT SELECT,INSERT ON public.precise_edges TO p2_api;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='p2_broker') THEN
  GRANT SELECT,INSERT ON public.precise_edges TO p2_broker;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='p2_operator') THEN
  GRANT SELECT ON public.precise_edges TO p2_operator;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='codespy_app') THEN
  GRANT SELECT,INSERT ON public.precise_edges TO codespy_app;
 END IF;
END $$;
"""

DOWN = r"""
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
 IF EXISTS(SELECT 1 FROM public.precise_edges) THEN
  RAISE EXCEPTION 'precise edges must be preserved' USING ERRCODE='23514'; END IF;
END $$;
DROP TABLE public.precise_edges;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)
