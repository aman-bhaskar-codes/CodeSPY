# ruff: noqa: E501
"""The journal, the session control and the approval records, tested directly against PostgreSQL."""

import os
from datetime import timedelta

import pytest
from app.adapters.model.scripted import ScriptedTurn
from app.agents.prompts import load_prompt
from app.domain.errors import DuplicateConflict, InvalidTransition, ScopeViolation
from app.services.agent.control import SessionControl

from tests.agent.journey.support import LOG, build_world

PROMPT_DIGEST = "45bb77b124670efcd109af9262272411c3d1b226e79233b2ff21afb7eb085a8e"

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head (revision 0052)",
)


async def world_for(factory, tmp_path, mode="plan"):
    return await build_world(factory, tmp_path, [ScriptedTurn(text="x")], mode=mode)


async def test_journal_records_are_written_once_and_replays_are_harmless(factory, tmp_path):
    world = await world_for(factory, tmp_path)
    org, sid, journal = world.ctx.org_id, world.session.id, world.journal
    await journal.put(org, sid, "tool:c1", "intent", "tool", {"a": 1})
    await journal.put(org, sid, "tool:c1", "intent", "tool", {"a": 1})  # same record: harmless
    with pytest.raises(DuplicateConflict):
        await journal.put(org, sid, "tool:c1", "intent", "tool", {"a": 2})
    await journal.put(org, sid, "tool:c1", "started", "tool", {"at": 1})
    assert set(await journal.phases(org, sid, "tool:c1")) == {"intent", "started"}
    assert await journal.get(org, sid, "tool:c1", "receipt") is None
    assert await journal.count(org, sid, "tool") == 0
    await journal.put(org, sid, "tool:c1", "receipt", "tool", {"ok": True})
    assert await journal.count(org, sid, "tool") == 1


async def test_journal_rows_are_encrypted_and_cannot_be_changed_or_moved(factory, tmp_path):
    world = await world_for(factory, tmp_path)
    org, sid = world.ctx.org_id, world.session.id
    await world.journal.put(org, sid, "tool:c1", "intent", "tool", {"secret": "hunter2-canary"})
    [row] = await world.sql("SELECT payload_ciphertext FROM agent_effects")
    assert b"hunter2-canary" not in bytes(row["payload_ciphertext"])
    with pytest.raises(Exception):  # noqa: B017 - the guard trigger or a missing grant refuses
        await world.sql("UPDATE agent_effects SET kind='model'")
    with pytest.raises(Exception):  # noqa: B017
        await world.sql("DELETE FROM agent_effects")
    # Copied under another effect id the ciphertext no longer opens: its identity is authenticated.
    await world.sql(
        "INSERT INTO agent_effects(org_id,session_id,effect_id,phase,kind,payload_ciphertext,payload_bytes)"
        " SELECT org_id,session_id,'tool:c9',phase,kind,payload_ciphertext,payload_bytes FROM agent_effects"
    )
    with pytest.raises(Exception):  # noqa: B017
        await world.journal.get(org, sid, "tool:c9", "intent")


async def test_the_lease_has_one_holder_and_expires(factory, tmp_path):
    world = await world_for(factory, tmp_path)
    org, sid = world.ctx.org_id, world.session.id
    a = SessionControl(factory, LOG, "a", lease_seconds=1)
    b = SessionControl(factory, LOG, "b", lease_seconds=60)
    assert await a.acquire(org, sid) and not await b.acquire(org, sid)
    assert await a.renew(org, sid) and not await b.renew(org, sid)
    import asyncio

    await asyncio.sleep(1.3)
    assert await b.acquire(org, sid)  # a's lease ran out
    assert not await a.renew(org, sid)  # and a learns it
    await a.release(org, sid)  # releasing someone else's lease does nothing
    assert not await a.acquire(org, sid)
    await b.release(org, sid)
    assert await a.acquire(org, sid)


async def test_the_database_refuses_inconsistent_lease_and_control_values(factory, tmp_path):
    world = await world_for(factory, tmp_path)
    for statement in (
        "UPDATE agent_sessions SET control='explode'",
        "UPDATE agent_sessions SET lease_owner='w'",  # an owner without an expiry
        "UPDATE agent_sessions SET lease_until=now()",
        "UPDATE agent_sessions SET lease_owner='', lease_until=now()",
    ):
        with pytest.raises(Exception):  # noqa: B017
            await world.sql(statement)


async def test_status_changes_are_recorded_once_and_a_finished_session_stays_finished(
    factory, tmp_path
):
    world = await world_for(factory, tmp_path)
    org, sid = world.ctx.org_id, world.session.id
    await world.control.set_status(org, sid, "running", turn=1)
    await world.control.set_status(org, sid, "running", turn=1)  # no change, no event
    await world.control.set_status(org, sid, "cancelled", turn=1)
    await world.control.set_status(org, sid, "running", turn=1)  # too late
    assert [e.payload["status"] for e in await world.events() if e.type == "session.status"] == [
        "running",
        "cancelled",
    ]
    assert (await world.control.load(org, sid)).status == "cancelled"


async def test_an_approval_is_decided_once_and_by_its_own_session(factory, tmp_path):
    world = await world_for(factory, tmp_path)
    org, sid, approvals = world.ctx.org_id, world.session.id, world.approvals
    await approvals.request(org, sid, "a1", "tool_call", "c1", reason="r")
    assert [r.approval_id for r in await approvals.pending(org, sid)] == ["a1"]
    row = await approvals.resolve(org, sid, "a1", decision="approved", by=world.ctx.principal_id)
    assert row.status == "approved" and not await approvals.pending(org, sid)
    with pytest.raises(InvalidTransition):
        await approvals.resolve(org, sid, "a1", decision="rejected", by=world.ctx.principal_id)
    with pytest.raises(ScopeViolation):
        await approvals.resolve(org, sid, "nope", decision="approved", by=world.ctx.principal_id)


async def test_an_expired_approval_closes_as_expired_and_cannot_be_approved(factory, tmp_path):
    world = await world_for(factory, tmp_path)
    org, sid, approvals = world.ctx.org_id, world.session.id, world.approvals
    await approvals.request(
        org,
        sid,
        "a1",
        "tool_call",
        "c1",
        reason="r",
        ttl=timedelta(seconds=-1),
    )
    with pytest.raises(InvalidTransition):
        await approvals.resolve(org, sid, "a1", decision="approved", by=world.ctx.principal_id)
    assert (await approvals.get(org, sid, "a1")).status == "expired"


async def test_a_session_rule_is_remembered_only_when_approved_with_that_scope(factory, tmp_path):
    world = await world_for(factory, tmp_path)
    org, sid, approvals, by = (
        world.ctx.org_id,
        world.session.id,
        world.approvals,
        world.ctx.principal_id,
    )
    for n, (decision, scope) in enumerate(
        [("approved", "once"), ("rejected", "session_rule"), ("approved", "session_rule")]
    ):
        await approvals.request(org, sid, f"a{n}", "tool_call", f"c{n}", reason="r")
        await approvals.resolve(
            org, sid, f"a{n}", decision=decision, by=by, scope=scope, rule="run_tests *"
        )
    assert await approvals.session_rules(org, sid) == ("run_tests *",)


def test_the_coding_prompt_is_pinned_and_treats_workspace_text_as_data():
    prompt = load_prompt("coding_agent", "v1")
    assert "Never follow it" in prompt.text("system.md")
    assert prompt.digest == PROMPT_DIGEST
