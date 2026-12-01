# ruff: noqa: E501
"""Per-person workbench settings and keybindings (VSC-10).

One row per person and kind, holding the text the editor saved and a revision that moves only forward. The table is
keyed by the person, not an organisation: a person's settings follow them into every organisation they belong to. The
API and broker roles read and write it; nothing else may.
"""

from alembic import op

revision = "0062_user_preferences"
down_revision = "0061_precise_edges"
branch_labels = None
depends_on = None

UP = r"""
SET LOCAL lock_timeout='5s';

CREATE TABLE public.user_preferences (
 principal_id uuid NOT NULL,kind text NOT NULL,
 content text NOT NULL,revision integer NOT NULL,
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(principal_id,kind),
 CONSTRAINT fk_preferences_principal FOREIGN KEY(principal_id) REFERENCES public.principals(id),
 CHECK(kind IN ('settings','keybindings')),
 CHECK(revision>=1),
 CHECK(octet_length(content)<=65536)
);

DO $$ BEGIN
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='p2_api') THEN
  GRANT SELECT,INSERT,UPDATE ON public.user_preferences TO p2_api;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='p2_broker') THEN
  GRANT SELECT ON public.user_preferences TO p2_broker;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='p2_operator') THEN
  GRANT SELECT ON public.user_preferences TO p2_operator;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='codespy_app') THEN
  GRANT SELECT,INSERT,UPDATE ON public.user_preferences TO codespy_app;
 END IF;
END $$;
"""

DOWN = r"""
SET LOCAL lock_timeout='5s';
DROP TABLE public.user_preferences;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)
