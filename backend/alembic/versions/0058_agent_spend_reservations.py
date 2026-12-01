# ruff: noqa: E501
"""Reserve agent model spend before the call, settle it after.

``agent_spend_reservations`` has one row per model call (``effect_id`` is the loop's ``model:{turn}:{step}``).
A call reserves an upper estimate while holding the organisation's ``agent_daily_spend`` row lock, so two
sessions cannot both take the last of the cap; the row is settled once with the real cost (the only writer
of daily spend for model calls), or released when the call never started.
"""

from alembic import op

revision = "0058_agent_spend_reservations"
down_revision = "0057_agent_retention"
branch_labels = None
depends_on = None

UP = r"""
SET LOCAL lock_timeout='5s';

CREATE TABLE public.agent_spend_reservations (
 org_id uuid NOT NULL,session_id uuid NOT NULL,effect_id text NOT NULL,
 reserved_micros bigint NOT NULL,settled_micros bigint,
 state text NOT NULL DEFAULT 'reserved',
 estimated boolean NOT NULL DEFAULT false,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 settled_at timestamptz,
 PRIMARY KEY(org_id,session_id,effect_id),
 CONSTRAINT fk_agent_reservation_org FOREIGN KEY(org_id) REFERENCES public.organizations(id),
 CHECK(state IN ('reserved','settled','released')),
 CHECK(reserved_micros>=0),
 CHECK(settled_micros IS NULL OR settled_micros>=0),
 CHECK((state='settled')=(settled_micros IS NOT NULL))
);
CREATE INDEX ix_agent_reservation_open ON public.agent_spend_reservations(org_id,created_at) WHERE state='reserved';

DO $$ BEGIN
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='p2_api') THEN
  GRANT SELECT ON public.agent_spend_reservations TO p2_api;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='p2_broker') THEN
  GRANT SELECT,INSERT,UPDATE ON public.agent_spend_reservations TO p2_broker;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='p2_operator') THEN
  GRANT SELECT ON public.agent_spend_reservations TO p2_operator;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='codespy_app') THEN
  GRANT SELECT,INSERT,UPDATE ON public.agent_spend_reservations TO codespy_app;
 END IF;
END $$;
"""

DOWN = r"""
SET LOCAL lock_timeout='5s';
DROP TABLE public.agent_spend_reservations;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)
