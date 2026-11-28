# ruff: noqa: E501
"""Agent audit trail and kill switches.

``agent_audit_events`` is an append-only, hash-chained record of what people and the agent did that
matters for trust: approvals, patch decisions, sessions started, terminals opened, switches thrown.
It never holds file contents, command output or message text, only identifiers and short facts. Each
row names the hash of the one before it (per organisation); the database rejects a row that does not
continue the chain, and rejects every update and delete, so a change after the fact needs more than
the application's roles can do and shows when the chain is verified.

``agent_kill_switches`` holds one row for the whole system (scope ``global``) and one per
organisation (scope ``org:<id>``). While a row is engaged the loop stops sessions at their next step.
"""

from alembic import op

revision = "0055_agent_audit"
down_revision = "0054_agent_checkpoints"
branch_labels = None
depends_on = None

UP = r"""
SET LOCAL lock_timeout='5s';

CREATE TABLE public.agent_audit_events (
 org_id uuid NOT NULL,seq bigint NOT NULL,
 session_id uuid,principal_id uuid,
 kind text NOT NULL,subject text NOT NULL,detail text NOT NULL,
 prev_hash char(64) NOT NULL,event_hash char(64) NOT NULL,
 at timestamptz NOT NULL,
 PRIMARY KEY(org_id,seq),
 CONSTRAINT fk_agent_audit_org FOREIGN KEY(org_id) REFERENCES public.organizations(id),
 CHECK(seq>=1),
 CHECK(kind ~ '^[a-z_.]{1,60}$'),
 CHECK(octet_length(subject)<=200),
 CHECK(octet_length(detail)<=4096),
 CHECK(prev_hash ~ '^[0-9a-f]{64}$'),
 CHECK(event_hash ~ '^[0-9a-f]{64}$')
);
CREATE FUNCTION public.codespy_agent_audit_guard() RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER AS $$
DECLARE last_seq bigint; last_hash char(64);
BEGIN
 SELECT seq,event_hash INTO last_seq,last_hash FROM public.agent_audit_events
  WHERE org_id=NEW.org_id ORDER BY seq DESC LIMIT 1;
 IF last_seq IS NULL THEN
  IF NEW.seq<>1 OR NEW.prev_hash<>repeat('0',64) THEN
   RAISE EXCEPTION 'the audit chain starts at 1 with a zero hash' USING ERRCODE='23514'; END IF;
 ELSIF NEW.seq<>last_seq+1 OR NEW.prev_hash<>last_hash THEN
  RAISE EXCEPTION 'an audit event must continue the chain' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER guard_agent_audit BEFORE INSERT ON public.agent_audit_events
 FOR EACH ROW EXECUTE FUNCTION public.codespy_agent_audit_guard();
CREATE TRIGGER guard_agent_audit_immutable BEFORE UPDATE OR DELETE ON public.agent_audit_events
 FOR EACH ROW EXECUTE FUNCTION public.codespy_reject_mutation();
REVOKE ALL ON FUNCTION public.codespy_agent_audit_guard() FROM PUBLIC;

CREATE TABLE public.agent_kill_switches (
 scope text PRIMARY KEY,
 engaged boolean NOT NULL DEFAULT false,
 reason text NOT NULL DEFAULT '',
 set_by uuid,
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK(scope='global' OR scope ~ '^org:[0-9a-f-]{36}$'),
 CHECK(octet_length(reason)<=500)
);

DO $$ BEGIN
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='p2_api') THEN
  GRANT SELECT,INSERT ON public.agent_audit_events TO p2_api;
  GRANT SELECT,INSERT,UPDATE ON public.agent_kill_switches TO p2_api;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='p2_broker') THEN
  GRANT SELECT,INSERT ON public.agent_audit_events TO p2_broker;
  GRANT SELECT ON public.agent_kill_switches TO p2_broker;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='p2_operator') THEN
  GRANT SELECT ON public.agent_audit_events TO p2_operator;
  GRANT SELECT,INSERT,UPDATE ON public.agent_kill_switches TO p2_operator;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='codespy_app') THEN
  GRANT SELECT,INSERT ON public.agent_audit_events TO codespy_app;
  GRANT SELECT,INSERT,UPDATE ON public.agent_kill_switches TO codespy_app;
 END IF;
END $$;
"""

DOWN = r"""
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
 IF EXISTS(SELECT 1 FROM public.agent_audit_events) THEN
  RAISE EXCEPTION 'the audit trail must be preserved' USING ERRCODE='23514'; END IF;
END $$;
DROP TABLE public.agent_audit_events;
DROP FUNCTION public.codespy_agent_audit_guard();
DROP TABLE public.agent_kill_switches;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)
