# ruff: noqa: E501
"""Retention: finished sessions past their time go, with everything they hold, and nothing else does."""

import os
from uuid import uuid4

import pytest
from app.adapters.model.scripted import ScriptedTurn
from app.services.agent.audit import AuditLog
from app.services.agent.retention import AgentRetention, RetentionService
from sqlalchemy.exc import DBAPIError

from tests.agent.journey.support import build_world, patch_call

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)

TABLES = [
    "agent_events",
    "agent_effects",
    "agent_approvals",
    "agent_session_checkpoints",
    "agent_checkpoints",
    "workspaces",
    "agent_sessions",
]


async def count(world, table, session_id=None, org=None):
    org = org or world.ctx.org_id
    where = "org_id = :o" + (" and id = :s" if table == "agent_sessions" and session_id else "")
    if session_id and table != "agent_sessions":
        where += " and session_id = :s"
    rows = await world.sql(f"select count(*) as n from {table} where {where}", o=org, s=session_id)  # noqa: S608
    return rows[0]["n"]


async def revisions(world):
    rows = await world.sql(
        "select count(*) as n from workspace_revisions where org_id = :o", o=world.ctx.org_id
    )
    return rows[0]["n"]


async def finished_world(factory, tmp_path, status="completed", age_days=40):
    audit = AuditLog()
    world = await build_world(
        factory,
        tmp_path,
        [ScriptedTurn(text="x", tool_calls=[patch_call("c1")]), ScriptedTurn(text="done")],
        mode="act",
        audit=audit,
    )
    await world.say("change the file", key="k1")
    pending = await world.approvals.pending(world.ctx.org_id, world.session.id)
    await world.answer(pending[0].approval_id)
    await world.scheduler.drain()
    # The session guard stamps updated_at on every change, so to age a session the test (as the table's
    # owner) switches that guard off for this one statement.
    await world.sql("alter table agent_sessions disable trigger guard_agent_session")
    await world.sql(
        "update agent_sessions set status = :st, updated_at = now() - make_interval(days => :age)"
        " where org_id = :o and id = :i",
        st=status,
        age=age_days,
        o=world.ctx.org_id,
        i=world.session.id,
    )
    await world.sql("alter table agent_sessions enable trigger guard_agent_session")
    return world, audit


async def test_an_expired_finished_session_is_removed_with_everything_it_holds(factory, tmp_path):
    world, audit = await finished_world(factory, tmp_path)
    sid = world.session.id
    assert await count(world, "agent_events", sid) > 0 and await revisions(world) > 0
    removed = await RetentionService(factory).run_once()
    assert removed == 1
    for table in TABLES:
        assert await count(world, table, sid) == 0, table
    assert await revisions(world) == 0
    # The audit trail is kept, and still verifies.
    kinds = [e.kind for e in await _audit(world, audit)]
    assert "session.created" in kinds and "approval.decided" in kinds
    assert (await audit.verify(factory, world.ctx.org_id)).ok


async def _audit(world, audit):
    async with world.factory() as s, s.begin():
        return await audit.read(s, world.ctx.org_id, 0, 100)


@pytest.mark.parametrize("status", ["idle", "running", "waiting_approval", "interrupted"])
async def test_a_session_that_has_not_ended_is_never_removed(factory, tmp_path, status):
    world, _ = await finished_world(factory, tmp_path, status)
    assert await RetentionService(factory).run_once() == 0
    assert await count(world, "agent_sessions", world.session.id) == 1
    assert await count(world, "agent_events", world.session.id) > 0


async def test_a_session_inside_its_retention_period_stays(factory, tmp_path):
    world, _ = await finished_world(factory, tmp_path, "cancelled", age_days=10)
    assert await RetentionService(factory).run_once() == 0
    assert await count(world, "agent_sessions", world.session.id) == 1
    assert await RetentionService(factory, AgentRetention(5)).run_once() == 1


async def test_only_the_named_organisation_is_purged(factory, tmp_path):
    mine, _ = await finished_world(factory, tmp_path / "a", "failed")
    theirs, _ = await finished_world(factory, tmp_path / "b", "failed")
    assert mine.ctx.org_id != theirs.ctx.org_id
    service = RetentionService(factory)
    assert await service.purge_organisation(mine.ctx.org_id, service.cutoff()) == 1
    assert await count(mine, "agent_sessions", mine.session.id) == 0
    assert await count(theirs, "agent_sessions", theirs.session.id, theirs.ctx.org_id) == 1
    assert await count(theirs, "agent_events", theirs.session.id, theirs.ctx.org_id) > 0


async def test_a_large_backlog_is_removed_in_batches(factory, tmp_path):
    world, _ = await finished_world(factory, tmp_path, "completed")
    await world.sql(
        "insert into agent_sessions (org_id, id, repository_id, base_snapshot_id, principal_id,"
        " mode, model_profile, limits_json, status, updated_at) select org_id, gen_random_uuid(), repository_id,"
        " base_snapshot_id, principal_id, mode, model_profile, limits_json, 'completed', now() - interval '40 days'"
        " from agent_sessions, generate_series(1, 204) where id = :m",
        m=world.session.id,
    )
    assert await RetentionService(factory).run_once() == 205
    assert await count(world, "agent_sessions") == 0


async def test_the_guards_still_refuse_every_other_delete_and_update(factory, tmp_path):
    world, _ = await finished_world(factory, tmp_path)
    for statement in (
        "delete from agent_events where org_id = :o",
        "update agent_events set kind = kind where org_id = :o",
        "delete from agent_sessions where org_id = :o",
        "delete from agent_approvals where org_id = :o",
        "update workspace_revisions set author = author where org_id = :o",
    ):
        with pytest.raises(DBAPIError):
            await world.sql(statement, o=world.ctx.org_id)
    assert await count(world, "agent_events", world.session.id) > 0


async def test_the_function_refuses_a_young_cutoff_and_a_bad_batch(factory, tmp_path):
    world, _ = await finished_world(factory, tmp_path)
    org = world.ctx.org_id
    with pytest.raises(DBAPIError):
        await world.sql("select codespy_purge_agent_sessions(:o, now(), 10)", o=org)
    with pytest.raises(DBAPIError):
        await world.sql(
            "select codespy_purge_agent_sessions(:o, now() - interval '3 days', 0)", o=org
        )
    with pytest.raises(DBAPIError):
        await world.sql(
            "select codespy_purge_agent_sessions(:o, now() - interval '3 days', 5000)", o=org
        )
    assert await count(world, "agent_sessions", world.session.id) == 1


def test_a_retention_period_under_two_days_is_refused():
    with pytest.raises(ValueError):
        AgentRetention(1)
    assert uuid4()


async def test_only_the_worker_and_operator_roles_may_run_the_purge(factory, tmp_path):
    world, _ = await finished_world(factory, tmp_path)
    rows = await world.sql(
        "select r.rolname, has_function_privilege(r.rolname,"
        " 'public.codespy_purge_agent_sessions(uuid,timestamptz,integer)', 'execute') as ok"
        " from pg_roles r where r.rolname in ('p2_api','p2_broker','p2_operator')"
    )
    allowed = {r["rolname"]: r["ok"] for r in rows}
    assert allowed.get("p2_broker") is True
    assert allowed.get("p2_operator", True) is True  # where that role exists
    assert allowed.get("p2_api") is False
    deletes = await world.sql(
        "select count(*) as n from information_schema.role_table_grants"
        " where grantee in ('p2_api','p2_broker','p2_operator') and privilege_type = 'DELETE'"
        " and table_name in ('agent_events','agent_sessions','agent_approvals','agent_effects',"
        "'workspaces','workspace_revisions','workspace_checkpoints','agent_checkpoints',"
        "'agent_session_checkpoints')"
    )
    assert deletes[0]["n"] == 0  # no role can delete these tables directly


def test_the_retention_migration_goes_down_and_up_and_restores_the_guards():
    from scripts import phase2_db as harness

    values = {k: v for k, v in os.environ.items() if k.startswith("CODESPY_TEST_")}
    name = harness.create_database(values, "agent_retention_migration")
    try:
        harness.migrate(values, name, "0057_agent_retention")
        harness.migrate(values, name, "0056_agent_limits", downgrade=True)
        with harness.connect(values, name) as conn:
            fn = conn.execute(
                "select count(*) from pg_proc where proname in"
                " ('codespy_purge_agent_sessions','codespy_reject_mutation_unless_purge')"
            ).fetchone()[0]
            assert fn == 0
            guard = conn.execute(
                "select p.proname from pg_trigger t join pg_proc p on p.oid = t.tgfoid"
                " where t.tgname = 'guard_agent_event_immutable'"
            ).fetchone()[0]
            assert guard == "codespy_reject_mutation"  # the original, strict guard is back
        harness.migrate(values, name, "0057_agent_retention")
        with harness.connect(values, name) as conn:
            guard = conn.execute(
                "select p.proname from pg_trigger t join pg_proc p on p.oid = t.tgfoid"
                " where t.tgname = 'guard_agent_event_immutable'"
            ).fetchone()[0]
            assert guard == "codespy_reject_mutation_unless_purge"
    finally:
        harness.drop_database(values, name)
