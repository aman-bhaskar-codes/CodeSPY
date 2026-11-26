# ruff: noqa: E501
"""The hunks a person chose when answering a patch approval.

A patch approval may be answered with a subset of the patch's hunks. The choice travels from the API,
which records it with the answer, to the agent loop, which applies only those hunks. It is written
once, together with the decision, and read by the loop; a NULL means "the whole patch".
"""

from alembic import op

revision = "0053_patch_selection"
down_revision = "0052_agent_effects"
branch_labels = None
depends_on = None

UP = r"""
SET LOCAL lock_timeout='5s';

ALTER TABLE public.agent_approvals
 ADD COLUMN hunks_json jsonb,
 ADD CONSTRAINT ck_agent_approval_hunks CHECK(
   hunks_json IS NULL OR (jsonb_typeof(hunks_json)='array' AND jsonb_array_length(hunks_json) <= 1000)),
 ADD CONSTRAINT ck_agent_approval_hunks_subject CHECK(hunks_json IS NULL OR subject_kind='patch');

DO $$ BEGIN
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='p2_api') THEN
  GRANT UPDATE(hunks_json) ON public.agent_approvals TO p2_api;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='p2_broker') THEN
  GRANT UPDATE(hunks_json) ON public.agent_approvals TO p2_broker;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='codespy_app') THEN
  GRANT UPDATE(hunks_json) ON public.agent_approvals TO codespy_app;
 END IF;
END $$;
"""

DOWN = r"""
SET LOCAL lock_timeout='5s';
ALTER TABLE public.agent_approvals
 DROP CONSTRAINT ck_agent_approval_hunks_subject,
 DROP CONSTRAINT ck_agent_approval_hunks,
 DROP COLUMN hunks_json;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)
