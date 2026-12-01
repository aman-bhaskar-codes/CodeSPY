# ruff: noqa: E501
"""Agent checkpoints: where a session's workspace and conversation can be taken back to.

One row per checkpoint the agent made after a workspace revision. It maps the session-local id
(``cp1``, ``cp2``, ...) to the workspace revision, the sandbox's checkpoint reference (encrypted:
its label may name a command) and the event sequence at that moment, which is the conversation
boundary a restore rewinds to. Rows are written once and never changed. A revision has at most one
checkpoint, so a loop that runs again after a crash finds its checkpoint instead of making another.
"""

from alembic import op

revision = "0054_agent_checkpoints"
down_revision = "0053_patch_selection"
branch_labels = None
depends_on = None

UP = r"""
SET LOCAL lock_timeout='5s';

CREATE TABLE public.agent_checkpoints (
 org_id uuid NOT NULL,session_id uuid NOT NULL,cp_number integer NOT NULL,
 revision bigint NOT NULL,boundary_seq bigint NOT NULL,turn integer NOT NULL,
 ref_ciphertext bytea NOT NULL,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(org_id,session_id,cp_number),
 CONSTRAINT uq_agent_checkpoint_revision UNIQUE(org_id,session_id,revision),
 CONSTRAINT fk_agent_checkpoint2_session FOREIGN KEY(org_id,session_id) REFERENCES public.agent_sessions(org_id,id),
 CHECK(cp_number>=1),
 CHECK(revision>=0),
 CHECK(boundary_seq>=1),
 CHECK(turn>=0),
 CHECK(octet_length(ref_ciphertext) BETWEEN 29 AND 8192)
);
CREATE FUNCTION public.codespy_agent_cp_guard() RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER AS $$
DECLARE top integer;
BEGIN
 SELECT coalesce(max(cp_number),0) INTO top FROM public.agent_checkpoints
  WHERE org_id=NEW.org_id AND session_id=NEW.session_id;
 IF NEW.cp_number<>top+1 THEN
  RAISE EXCEPTION 'agent checkpoint number must follow its predecessor' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER guard_agent_cp BEFORE INSERT ON public.agent_checkpoints
 FOR EACH ROW EXECUTE FUNCTION public.codespy_agent_cp_guard();
CREATE TRIGGER guard_agent_cp_immutable BEFORE UPDATE OR DELETE ON public.agent_checkpoints
 FOR EACH ROW EXECUTE FUNCTION public.codespy_reject_mutation();
REVOKE ALL ON FUNCTION public.codespy_agent_cp_guard() FROM PUBLIC;

DO $$ BEGIN
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='p2_api') THEN
  GRANT SELECT(org_id,session_id,cp_number,revision,boundary_seq,turn,created_at) ON public.agent_checkpoints TO p2_api;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='p2_broker') THEN
  GRANT SELECT,INSERT ON public.agent_checkpoints TO p2_broker;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='p2_operator') THEN
  GRANT SELECT(org_id,session_id,cp_number,revision,boundary_seq,turn,created_at) ON public.agent_checkpoints TO p2_operator;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='codespy_app') THEN
  GRANT SELECT,INSERT ON public.agent_checkpoints TO codespy_app;
 END IF;
END $$;
"""

DOWN = r"""
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
 IF EXISTS(SELECT 1 FROM public.agent_checkpoints) THEN
  RAISE EXCEPTION 'agent checkpoint history must be preserved' USING ERRCODE='23514'; END IF;
END $$;
DROP TABLE public.agent_checkpoints;
DROP FUNCTION public.codespy_agent_cp_guard();
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)
