# ruff: noqa: E501
"""The usage ledger: one append-only row per metered thing (BIZ-0).

``usage_events`` records what the product consumed (model tokens, sandbox time, terminal time, embeddings,
analysis jobs) per organisation. A row is written in the same transaction as the work it describes, once
(``unique (org_id, source, source_id, meter)``), and can never be changed or removed: the API and worker
roles hold INSERT and SELECT only, and a trigger refuses UPDATE and DELETE for everyone.
"""

from alembic import op

revision = "0059_usage_events"
down_revision = "0058_agent_spend_reservations"
branch_labels = None
depends_on = None

UP = r"""
SET LOCAL lock_timeout='5s';

CREATE TABLE public.usage_events (
 org_id uuid NOT NULL,id uuid NOT NULL DEFAULT gen_random_uuid(),
 principal_id uuid,repository_id uuid,session_id uuid,
 source text NOT NULL,source_id text NOT NULL,meter text NOT NULL,
 quantity bigint NOT NULL,unit text NOT NULL,
 unit_cost_micros bigint,cost_micros bigint NOT NULL DEFAULT 0,
 model_id text,profile text,
 occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(org_id,id),
 CONSTRAINT fk_usage_org FOREIGN KEY(org_id) REFERENCES public.organizations(id),
 CONSTRAINT uq_usage_event UNIQUE(org_id,source,source_id,meter),
 CHECK(quantity>=0),CHECK(cost_micros>=0),CHECK(unit_cost_micros IS NULL OR unit_cost_micros>=0),
 CHECK(source IN ('agent_model','agent_sandbox','agent_terminal','investigation_model','embedding','analysis_job')),
 CHECK(unit IN ('tokens','seconds','gb_seconds','jobs')),
 CHECK(meter ~ '^[a-z0-9_]{1,60}$'),
 CHECK(octet_length(source_id)<=200),
 CHECK(profile IS NULL OR profile IN ('agent','fast','deep'))
);
CREATE INDEX ix_usage_org_time ON public.usage_events(org_id,occurred_at);
CREATE INDEX ix_usage_org_session ON public.usage_events(org_id,session_id) WHERE session_id IS NOT NULL;
CREATE TRIGGER guard_usage_immutable BEFORE UPDATE OR DELETE ON public.usage_events
 FOR EACH ROW EXECUTE FUNCTION public.codespy_reject_mutation();

DO $$ BEGIN
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='p2_api') THEN
  GRANT SELECT,INSERT ON public.usage_events TO p2_api;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='p2_broker') THEN
  GRANT SELECT,INSERT ON public.usage_events TO p2_broker;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='p2_operator') THEN
  GRANT SELECT ON public.usage_events TO p2_operator;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='codespy_app') THEN
  GRANT SELECT,INSERT ON public.usage_events TO codespy_app;
 END IF;
END $$;
"""

DOWN = r"""
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
 IF EXISTS(SELECT 1 FROM public.usage_events) THEN
  RAISE EXCEPTION 'the usage ledger must be preserved' USING ERRCODE='23514'; END IF;
END $$;
DROP TABLE public.usage_events;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)
