# ruff: noqa: E501, S608
"""Retention for finished agent sessions.

The tables that hold a session are immutable on purpose: no application role may update or delete
a row. Retention needs one narrow way to delete, so the guards on these tables now let a DELETE
through only while the transaction says it is a purge (``codespy.purge``), and nothing can say so
usefully except ``codespy_purge_agent_sessions``, a SECURITY DEFINER function that no one may run
but the worker and operator roles. No application role has DELETE on any of these tables, so the
setting alone gives nothing. The function removes only sessions that have ended (completed, failed
or cancelled), only those last changed before a cutoff at least a day old, for one organisation, in
batches. The audit trail is not touched: it has no foreign key to a session and is kept.
"""

from alembic import op

revision = "0057_agent_retention"
down_revision = "0056_agent_limits"
branch_labels = None
depends_on = None

# (table, trigger, timing events)
GUARDS = [
    ("agent_effects", "guard_agent_effect_immutable", "UPDATE OR DELETE"),
    ("workspaces", "guard_workspace_no_delete", "DELETE"),
    ("workspace_revisions", "guard_workspace_revision_immutable", "UPDATE OR DELETE"),
    ("workspace_checkpoints", "guard_workspace_checkpoint_immutable", "UPDATE OR DELETE"),
    ("agent_sessions", "guard_agent_session_no_delete", "DELETE"),
    ("agent_events", "guard_agent_event_immutable", "UPDATE OR DELETE"),
    ("agent_session_checkpoints", "guard_agent_checkpoint_immutable", "UPDATE OR DELETE"),
    ("agent_approvals", "guard_agent_approval_no_delete", "DELETE"),
    ("agent_checkpoints", "guard_agent_cp_immutable", "UPDATE OR DELETE"),
]


def _guards(function: str) -> str:
    return "\n".join(
        f"DROP TRIGGER {trigger} ON public.{table};\n"
        f"CREATE TRIGGER {trigger} BEFORE {events} ON public.{table}\n"
        f" FOR EACH ROW EXECUTE FUNCTION public.{function}();"
        for table, trigger, events in GUARDS
    )


UP = (
    r"""
SET LOCAL lock_timeout='5s';

CREATE FUNCTION public.codespy_reject_mutation_unless_purge() RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER AS $$
BEGIN
 IF TG_OP='DELETE' AND current_setting('codespy.purge', true)='on' THEN RETURN OLD; END IF;
 RAISE EXCEPTION 'immutable record' USING ERRCODE='23514', CONSTRAINT='guard_immutable';
END $$;
"""
    + _guards("codespy_reject_mutation_unless_purge")
    + r"""

CREATE FUNCTION public.codespy_purge_agent_sessions(p_org uuid, p_cutoff timestamptz, p_limit integer)
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE ids uuid[]; n integer;
BEGIN
 IF p_limit IS NULL OR p_limit < 1 OR p_limit > 1000 THEN
  RAISE EXCEPTION 'a purge handles 1 to 1000 sessions' USING ERRCODE='22023'; END IF;
 IF p_cutoff IS NULL OR p_cutoff > clock_timestamp() - interval '1 day' THEN
  RAISE EXCEPTION 'the retention cutoff must be at least a day old' USING ERRCODE='22023'; END IF;
 SELECT array_agg(id) INTO ids FROM (
  SELECT id FROM public.agent_sessions
   WHERE org_id=p_org AND status IN ('completed','failed','cancelled') AND updated_at < p_cutoff
   ORDER BY updated_at LIMIT p_limit FOR UPDATE SKIP LOCKED) picked;
 IF ids IS NULL THEN RETURN 0; END IF;
 n := array_length(ids,1);
 PERFORM set_config('codespy.purge','on',true);
 DELETE FROM public.workspace_revisions WHERE org_id=p_org AND workspace_id IN
  (SELECT id FROM public.workspaces WHERE org_id=p_org AND session_id=ANY(ids));
 DELETE FROM public.workspace_checkpoints WHERE org_id=p_org AND workspace_id IN
  (SELECT id FROM public.workspaces WHERE org_id=p_org AND session_id=ANY(ids));
 DELETE FROM public.workspaces WHERE org_id=p_org AND session_id=ANY(ids);
 DELETE FROM public.agent_effects WHERE org_id=p_org AND session_id=ANY(ids);
 DELETE FROM public.agent_approvals WHERE org_id=p_org AND session_id=ANY(ids);
 DELETE FROM public.agent_session_checkpoints WHERE org_id=p_org AND session_id=ANY(ids);
 DELETE FROM public.agent_checkpoints WHERE org_id=p_org AND session_id=ANY(ids);
 DELETE FROM public.agent_events WHERE org_id=p_org AND session_id=ANY(ids);
 DELETE FROM public.agent_sessions WHERE org_id=p_org AND id=ANY(ids);
 PERFORM set_config('codespy.purge','off',true);
 RETURN n;
END $$;
REVOKE ALL ON FUNCTION public.codespy_purge_agent_sessions(uuid,timestamptz,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.codespy_reject_mutation_unless_purge() FROM PUBLIC;
DO $$ BEGIN
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='p2_broker') THEN
  GRANT EXECUTE ON FUNCTION public.codespy_purge_agent_sessions(uuid,timestamptz,integer) TO p2_broker;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='p2_operator') THEN
  GRANT EXECUTE ON FUNCTION public.codespy_purge_agent_sessions(uuid,timestamptz,integer) TO p2_operator;
 END IF;
END $$;
"""
)

DOWN = (
    r"""
SET LOCAL lock_timeout='5s';
DROP FUNCTION public.codespy_purge_agent_sessions(uuid,timestamptz,integer);
"""
    + _guards("codespy_reject_mutation")
    + r"""
DROP FUNCTION public.codespy_reject_mutation_unless_purge();
"""
)


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)
