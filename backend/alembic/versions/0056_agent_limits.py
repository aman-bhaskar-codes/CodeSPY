# ruff: noqa: E501
"""Agent rate limits: token buckets per person and what an organisation has spent today.

``agent_rate_buckets`` holds one bucket per organisation, person and kind of command; taking a token
is one statement, so two requests cannot both take the last one. ``agent_daily_spend`` is the
running total of model charges per organisation and UTC day, which the daily cost cap reads.
"""

from alembic import op

revision = "0056_agent_limits"
down_revision = "0055_agent_audit"
branch_labels = None
depends_on = None

UP = r"""
SET LOCAL lock_timeout='5s';

CREATE TABLE public.agent_rate_buckets (
 org_id uuid NOT NULL,principal_id uuid NOT NULL,bucket text NOT NULL,
 tokens double precision NOT NULL,
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(org_id,principal_id,bucket),
 CONSTRAINT fk_agent_bucket_org FOREIGN KEY(org_id) REFERENCES public.organizations(id),
 CHECK(bucket ~ '^[a-z_]{1,40}$'),
 CHECK(tokens>=0)
);
CREATE TABLE public.agent_daily_spend (
 org_id uuid NOT NULL,day date NOT NULL,cost_micros bigint NOT NULL DEFAULT 0,
 PRIMARY KEY(org_id,day),
 CONSTRAINT fk_agent_spend_org FOREIGN KEY(org_id) REFERENCES public.organizations(id),
 CHECK(cost_micros>=0)
);

DO $$ BEGIN
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='p2_api') THEN
  GRANT SELECT,INSERT,UPDATE ON public.agent_rate_buckets TO p2_api;
  GRANT SELECT ON public.agent_daily_spend TO p2_api;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='p2_broker') THEN
  GRANT SELECT,INSERT,UPDATE ON public.agent_rate_buckets TO p2_broker;
  GRANT SELECT,INSERT,UPDATE ON public.agent_daily_spend TO p2_broker;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='p2_operator') THEN
  GRANT SELECT ON public.agent_rate_buckets,public.agent_daily_spend TO p2_operator;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='codespy_app') THEN
  GRANT SELECT,INSERT,UPDATE,DELETE ON public.agent_rate_buckets TO codespy_app;
  GRANT SELECT,INSERT,UPDATE ON public.agent_daily_spend TO codespy_app;
 END IF;
END $$;
"""

DOWN = r"""
SET LOCAL lock_timeout='5s';
DROP TABLE public.agent_rate_buckets;
DROP TABLE public.agent_daily_spend;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)
