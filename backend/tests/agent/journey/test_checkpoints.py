# ruff: noqa: E501
"""Checkpoints after the agent's revisions, and restore of files, conversation or both."""

import hashlib
import os
from uuid import uuid4

import pytest
from app.adapters.model.scripted import ScriptedTurn
from app.adapters.sandbox.fake import ScriptedExec
from app.domain.errors import InvalidTransition, ScopeViolation
from app.services.agent.policy import PolicyV1
from sqlalchemy.exc import DBAPIError, IntegrityError

from tests.agent.journey.support import build_world, call, patch_call

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head (revision 0054)",
)

PATCHED = b"def main():\n    return 2\n"
ALLOW = PolicyV1(auto_apply_edits=True, session_rules=("*",))


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


async def build(factory, tmp_path, turns):
    world = await build_world(factory, tmp_path, turns, mode="act", policy=ALLOW)
    world.sandbox.script(("build",), ScriptedExec(stdout="built\n", writes={"dist/a.js": b"x"}))
    return world


def two_revisions():
    return [
        ScriptedTurn(text="Patching.", tool_calls=[patch_call("c1")]),
        ScriptedTurn(text="Building.", tool_calls=[call("c2", "run_command", argv=["build"])]),
        ScriptedTurn(text="Done."),
    ]


async def worked(factory, tmp_path, extra=()):
    world = await build(factory, tmp_path, [*two_revisions(), *extra])
    await world.say("Fix it")
    return world


async def files(world):
    handle = (
        await world.workspaces.open(
            world.ctx, world.session.id, world.session.repository_id, world.session.snapshot_id
        )
    ).handle
    return dict(await world.sandbox.file_hashes(handle))


async def restore(world, checkpoint, scope, ctx=None):
    await world.commands.restore_checkpoint(ctx or world.ctx, world.session.id, checkpoint, scope)


def seen(world):
    return [(m.role, m.text[:12]) for m in world.model.requests[-1].messages]


# --- creation -------------------------------------------------------------------------------------


async def test_a_checkpoint_follows_each_revision_the_agent_makes(factory, tmp_path):
    world = await worked(factory, tmp_path)
    events = await world.events()
    assert all(e.payload["author"] == "agent" for e in events if e.type == "workspace.revision")
    created = [e for e in events if e.type == "checkpoint.created"]
    assert [e.payload["checkpoint_id"] for e in created] == ["cp1", "cp2"]
    assert [e.payload["revision"] for e in created] == [1, 2]
    assert created[0].payload["label"] == "After applying 1 hunk(s)"
    assert created[1].payload["label"] == "After running build"
    assert all(e.turn == 1 for e in created)
    for rev in (1, 2):  # the revision event comes first and the checkpoint right after it
        at = next(
            i
            for i, e in enumerate(events)
            if e.type == "workspace.revision" and e.payload["revision"] == rev
        )
        assert events[at + 1].type == "checkpoint.created"
        assert events[at + 1].payload["revision"] == rev
    rows = await world.sql(
        "SELECT cp_number, revision, boundary_seq FROM agent_checkpoints ORDER BY cp_number"
    )
    assert [r["boundary_seq"] for r in rows] == [e.seq for e in created]


async def test_a_turn_that_changes_nothing_makes_no_checkpoint(factory, tmp_path):
    turns = [
        ScriptedTurn(text="Looking.", tool_calls=[call("c1", "list_files")]),
        ScriptedTurn(text="Nothing to do."),
    ]
    world = await build(factory, tmp_path, turns)
    await world.say("Look")
    assert "checkpoint.created" not in await world.types()


class WorkerKilled(BaseException):  # not an Exception: nothing in the loop may swallow it
    pass


async def test_a_crash_between_the_patch_and_its_checkpoint_loses_and_duplicates_nothing(
    factory, tmp_path
):
    turns = [
        ScriptedTurn(text="Patching.", tool_calls=[patch_call("c1")]),
        ScriptedTurn(text="Done."),
    ]
    world = await build(factory, tmp_path, turns)
    real = world.runner.checkpoints.ensure

    async def dies(*args, **kwargs):
        raise WorkerKilled

    world.runner.checkpoints.ensure = dies
    await world.commands.send_message(world.ctx, world.session.id, "Fix", request_key="k")
    with pytest.raises(WorkerKilled):
        await world.scheduler.tasks.pop()
    assert "checkpoint.created" not in await world.types()
    world.runner.checkpoints.ensure = real
    assert (await world.runner.run(world.ctx, world.session.id)).kind == "finished"
    assert (await world.runner.run(world.ctx, world.session.id)).kind == "finished"
    types = await world.types()
    assert types.count("workspace.revision") == 1 and types.count("checkpoint.created") == 1
    assert (await world.sql("SELECT count(*) AS n FROM agent_checkpoints"))[0]["n"] == 1
    assert (
        await world.workspaces.head(
            await world.workspaces.open(
                world.ctx, world.session.id, world.session.repository_id, world.session.snapshot_id
            )
        )
        == 1
    )


async def test_a_crash_between_a_commands_files_and_its_checkpoint_is_completed_on_replay(
    factory, tmp_path
):
    turns = [
        ScriptedTurn(text="Building.", tool_calls=[call("c1", "run_command", argv=["build"])]),
        ScriptedTurn(text="Done."),
    ]
    world = await build(factory, tmp_path, turns)

    async def dies(*args, **kwargs):
        raise WorkerKilled

    real = world.runner.checkpoints.ensure
    world.runner.checkpoints.ensure = dies
    await world.commands.send_message(world.ctx, world.session.id, "Build", request_key="k")
    with pytest.raises(WorkerKilled):
        await world.scheduler.tasks.pop()
    world.runner.checkpoints.ensure = real
    assert (await world.runner.run(world.ctx, world.session.id)).kind == "finished"
    created = [e for e in await world.events() if e.type == "checkpoint.created"]
    assert [e.payload["checkpoint_id"] for e in created] == ["cp1"]
    assert created[0].payload["label"] == "After running build"
    assert len(world.sandbox.exec_calls) == 1


# --- restore --------------------------------------------------------------------------------------


async def test_restoring_files_puts_them_back_and_records_a_user_revision(factory, tmp_path):
    world = await worked(factory, tmp_path)
    assert "dist/a.js" in await files(world)
    await restore(world, "cp1", "files")
    now = await files(world)
    assert "dist/a.js" not in now and now["src/app.py"] == sha(PATCHED)
    events = await world.events()
    revision = [e for e in events if e.type == "workspace.revision"][-1]
    assert revision.payload["author"] == "user" and revision.payload["revision"] == 3
    assert revision.payload["changed_paths"] == ["dist/a.js"]
    assert events[-1].type == "checkpoint.restored"
    assert events[-1].payload == {"checkpoint_id": "cp1", "restore": "files"}
    assert await world.status() == "idle"
    assert "checkpoint.created" not in [e.type for e in events[events.index(revision) :]]
    await restore(world, "cp2", "files")  # and forward again
    assert (await files(world))["dist/a.js"] == sha(b"x")
    await restore(world, "cp2", "files")  # restoring what is already there records no revision
    assert [e.type for e in await world.events()].count("workspace.revision") == 4


async def test_restoring_the_conversation_hides_what_came_after_and_keeps_the_files(
    factory, tmp_path
):
    world = await worked(factory, tmp_path, [ScriptedTurn(text="Fresh start.")])
    await restore(world, "cp1", "conversation")
    assert "dist/a.js" in await files(world)
    await world.say("Now what?", key="k2")
    assert seen(world) == [
        ("user", "Fix it"),
        ("assistant", "Patching."),
        ("tool", "Applied (wor"),
        ("user", "Now what?"),
    ]
    [assistant] = [m for m in world.model.requests[-1].messages if m.role == "assistant"]
    assert [c.id for c in assistant.tool_calls] == ["c1"]
    assert await world.status() == "idle"


async def test_restoring_both_does_both(factory, tmp_path):
    world = await worked(factory, tmp_path, [ScriptedTurn(text="Fresh start.")])
    await restore(world, "cp1", "both")
    assert "dist/a.js" not in await files(world)
    await world.say("Now what?", key="k2")
    assert [role for role, _ in seen(world)] == ["user", "assistant", "tool", "user"]
    assert (await world.events())[-1].type != "checkpoint.restored"  # the loop went on


async def test_restores_compose_sanely(factory, tmp_path):
    world = await worked(
        factory, tmp_path, [ScriptedTurn(text="Again."), ScriptedTurn(text="Third.")]
    )
    await restore(world, "cp2", "both")
    await restore(world, "cp1", "both")  # an older checkpoint after a newer one
    await restore(world, "cp1", "both")  # the same one twice
    with pytest.raises(InvalidTransition):  # cp2 was made in the span the first restore hid
        await restore(world, "cp2", "conversation")
    await restore(world, "cp2", "files")  # its files are still reachable
    assert (await files(world))["dist/a.js"] == sha(b"x")
    await world.say("Go on", key="k2")
    assert [role for role, _ in seen(world)] == ["user", "assistant", "tool", "user"]
    assert [e.type for e in await world.events()].count("checkpoint.restored") == 4


async def test_a_session_that_is_busy_refuses_a_restore(factory, tmp_path):
    world = await worked(factory, tmp_path)
    before = await world.types()
    assert await world.control.acquire(world.ctx.org_id, world.session.id)  # a loop holds the lease
    with pytest.raises(InvalidTransition):
        await restore(world, "cp1", "both")
    await world.control.release(world.ctx.org_id, world.session.id)
    for status in ("running", "waiting_approval"):
        await world.control.set_status(world.ctx.org_id, world.session.id, status)
        with pytest.raises(InvalidTransition):
            await restore(world, "cp1", "both")
        await world.control.set_status(world.ctx.org_id, world.session.id, "idle")
    assert (await world.types())[len(before) :] == [
        "session.status",
        "session.status",
        "session.status",
        "session.status",
    ]
    assert "dist/a.js" in await files(world)
    await world.control.set_status(world.ctx.org_id, world.session.id, "interrupted")
    await restore(world, "cp1", "files")  # an interrupted session accepts it
    assert not await world.sql("SELECT 1 FROM agent_sessions WHERE lease_owner IS NOT NULL")


async def test_unknown_checkpoints_and_other_principals_are_not_found(factory, tmp_path):
    world = await worked(factory, tmp_path)
    for bad in ("cp3", "cp0", "cp-1", "nope", "cp1; DROP", "CP1", ""):
        with pytest.raises(ScopeViolation):
            await restore(world, bad, "files")
    stranger = world.ctx.model_copy(update={"principal_id": uuid4()})
    with pytest.raises(ScopeViolation):
        await restore(world, "cp1", "both", stranger)
    assert "dist/a.js" in await files(world)
    assert (await world.types()).count("checkpoint.restored") == 0


# --- the table ------------------------------------------------------------------------------------


async def test_checkpoint_rows_are_immutable_and_numbered_in_order(factory, tmp_path):
    from sqlalchemy import text

    world = await worked(factory, tmp_path)
    async with world.factory() as s, s.begin():
        with pytest.raises(DBAPIError, match="immutable"):
            await s.execute(text("UPDATE agent_checkpoints SET turn=9"))
    async with world.factory() as s, s.begin():
        with pytest.raises(DBAPIError, match="immutable"):
            await s.execute(text("DELETE FROM agent_checkpoints"))
    ins = (
        "INSERT INTO agent_checkpoints(org_id,session_id,cp_number,revision,boundary_seq,turn,ref_ciphertext)"
        " VALUES(:o,:i,:n,:r,5,1,decode(repeat('00',40),'hex'))"
    )
    params = {"o": world.ctx.org_id, "i": world.session.id}
    for number, revision, match in (
        (4, 9, "predecessor"),
        (3, 2, "uq_agent_checkpoint_revision|duplicate"),
    ):
        with pytest.raises((DBAPIError, IntegrityError), match=match):
            async with world.factory() as s, s.begin():
                await s.execute(text(ins), {**params, "n": number, "r": revision})


def test_the_api_role_reads_no_checkpoint_secrets():
    from scripts import phase2_db as harness

    values = {k: v for k, v in os.environ.items() if k.startswith("CODESPY_TEST_")}
    name = harness.create_database(values, "agent_cp_roles")
    try:
        harness.migrate(values, name, "0054_agent_checkpoints")
        with harness.connect(values, name) as conn:

            def has(role, priv, column=None):
                if column:
                    sql = "SELECT has_column_privilege(%s,'public.agent_checkpoints',%s,%s)"
                    return conn.execute(sql, (role, column, priv)).fetchone()[0]
                sql = "SELECT has_table_privilege(%s,'public.agent_checkpoints',%s)"
                return conn.execute(sql, (role, priv)).fetchone()[0]

            assert not has("p2_api", "SELECT", "ref_ciphertext")
            assert has("p2_api", "SELECT", "boundary_seq")
            for role in ("p2_broker", "codespy_app"):
                assert has(role, "SELECT") and has(role, "INSERT")
                assert not has(role, "UPDATE") and not has(role, "DELETE")
            assert not has("p2_api", "INSERT")
    finally:
        harness.drop_database(values, name)
