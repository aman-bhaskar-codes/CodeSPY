"""The usage ledger (BIZ-0): written once, never changed, read by the right people."""

import os
from uuid import uuid4

import pytest
from app.adapters.model.scripted import ScriptedTurn
from app.adapters.sandbox.fake import ScriptedExec
from app.ports.agent_model import ModelUsage
from app.services.agent.audit import AuditLog, KillSwitch
from app.services.agent.limits import AgentLimits, LimitService
from app.services.agent.policy import PolicyV1
from app.services.usage import UsageRecorder, UsageWho
from sqlalchemy.exc import DBAPIError

from tests.agent.journey.support import build_world, call
from tests.agent.journey.test_audit_and_kill import client_for

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)


async def world_with(factory, tmp_path, turns=(), **kw):
    limits = LimitService(factory, AgentLimits(), UsageRecorder())
    world = await build_world(factory, tmp_path, list(turns), mode="act", limits=limits, **kw)
    return world, limits


async def usage(world, jobs=False, **where):
    clause = " and ".join(f"{k} = :{k}" for k in where)
    return await world.sql(
        "select source, source_id, meter, quantity, unit, cost_micros, principal_id, session_id "
        "from usage_events where org_id = :o"
        + ("" if jobs else " and source <> 'analysis_job'")
        + (f" and {clause}" if clause else "")
        + " order by source, meter",
        o=world.ctx.org_id,
        **where,
    )


async def test_a_model_call_writes_one_row_per_token_meter_and_carries_its_cost_once(
    factory, tmp_path
):
    world, _ = await world_with(
        factory, tmp_path, [ScriptedTurn(text="hi", usage=ModelUsage(120, 30, 7, 0, 1500))]
    )
    await world.say("hello", key="k1")
    rows = await usage(world, source="agent_model")
    assert [(r["meter"], r["quantity"]) for r in rows] == [
        ("cache_read_tokens", 7),
        ("input_tokens", 120),
        ("output_tokens", 30),
    ]  # the zero cache-write meter is not written
    assert sum(r["cost_micros"] for r in rows) == 1500  # the call's cost, counted once
    assert {r["source_id"] for r in rows} == {f"{world.session.id}:model:1:0"}
    assert all(r["principal_id"] == world.ctx.principal_id for r in rows)


async def test_a_replayed_settlement_writes_nothing_more(factory, tmp_path):
    world, limits = await world_with(
        factory, tmp_path, [ScriptedTurn(text="hi", usage=ModelUsage(10, 5, 0, 0, 900))]
    )
    await world.say("hello", key="k1")
    before = await usage(world)
    org, sid = world.ctx.org_id, world.session.id
    assert not await limits.settle(org, sid, "model:1:0", 900)
    assert await usage(world) == before


async def test_a_sandbox_command_writes_its_time_once(factory, tmp_path):
    turns = [
        ScriptedTurn(text="run", tool_calls=[call("c1", "run_command", argv=["build"])]),
        ScriptedTurn(text="done"),
    ]
    world, _ = await world_with(factory, tmp_path, turns, policy=PolicyV1(session_rules=("*",)))
    world.sandbox.script(("build",), ScriptedExec(stdout="ok\n"))
    await world.say("build", key="k1")
    rows = await usage(world, source="agent_sandbox")
    assert [r["meter"] for r in rows] == ["gb_seconds", "vcpu_seconds"]
    assert {r["source_id"] for r in rows} == {f"{world.session.id}:c1"}


async def test_the_recorder_is_idempotent_and_skips_empty_meters(factory, tmp_path):
    world, _ = await world_with(factory, tmp_path)
    who = UsageWho(world.ctx.org_id, world.ctx.principal_id)
    recorder = UsageRecorder()
    async with factory() as s, s.begin():
        assert await recorder.record_terminal(s, who, source_id="s:t1", seconds=42) == 1
        assert await recorder.record_terminal(s, who, source_id="s:t1", seconds=42) == 0
        assert await recorder.record_terminal(s, who, source_id="s:t2", seconds=0) == 0
        assert await recorder.record_job(s, who, job_id="j1", kind="inventory_snapshot") == 1
        assert (
            await recorder.record_embedding(s, who, source_id="e1", tokens=100, cost_micros=30) == 1
        )
    rows = await usage(world, jobs=True)
    assert [
        (r["source"], r["meter"], r["quantity"]) for r in rows if r["source_id"] != "s:t1"
    ] != []
    mine = [(r["source"], r["meter"], r["quantity"]) for r in rows]
    assert ("agent_terminal", "seconds", 42) in mine
    assert ("analysis_job", "inventory_snapshot", 1) in mine
    assert ("embedding", "input_tokens", 100) in mine
    assert sum(1 for r in rows if r["source_id"] == "s:t1") == 1


async def test_finishing_admission_wrote_one_job_row(factory, tmp_path):
    world, _ = await world_with(factory, tmp_path)
    jobs = await world.sql(
        "select meter, quantity from usage_events "
        "where org_id = :o and source = 'analysis_job' "
        "order by meter",
        o=world.ctx.org_id,
    )
    assert [(r["meter"], r["quantity"]) for r in jobs] == [("admit_source", 1)]


async def test_a_row_can_be_neither_changed_nor_removed(factory, tmp_path):
    world, _ = await world_with(factory, tmp_path)
    async with factory() as s, s.begin():
        await UsageRecorder().record_terminal(
            s, UsageWho(world.ctx.org_id), source_id="s:t", seconds=5
        )
    for statement in (
        "update usage_events set quantity = 1 where org_id = :o",
        "delete from usage_events where org_id = :o",
    ):
        with pytest.raises(DBAPIError):
            await world.sql(statement, o=world.ctx.org_id)
    assert len(await usage(world)) == 1


async def test_two_organisations_never_see_each_others_rows(factory, tmp_path):
    world, _ = await world_with(factory, tmp_path)
    other = uuid4()
    await world.sql(
        "insert into organizations (id, slug, display_name) values (:i, :s, 'other')",
        i=other,
        s=f"o-{other}",
    )
    async with factory() as s, s.begin():
        recorder = UsageRecorder()
        await recorder.record_terminal(s, UsageWho(world.ctx.org_id), source_id="s:t", seconds=5)
        await recorder.record_terminal(s, UsageWho(other), source_id="s:t", seconds=9)
    mine = await usage(world)
    assert [r["quantity"] for r in mine] == [
        5
    ]  # the same source id in another organisation is its own row
    client, _ = await client_for(world, AuditLog(), KillSwitch(factory))
    try:
        assert (await client.get(f"/api/v1/orgs/{other}/usage")).status_code == 404
    finally:
        await client.aclose()


async def test_administrators_read_a_grouped_summary_and_members_get_404(factory, tmp_path):
    world, _ = await world_with(
        factory, tmp_path, [ScriptedTurn(text="hi", usage=ModelUsage(100, 20, 0, 0, 2500))]
    )
    await world.say("hello", key="k1")
    org = str(world.ctx.org_id)
    client, _ = await client_for(world, AuditLog(), KillSwitch(factory))
    try:
        by_meter = (
            await client.get(f"/api/v1/orgs/{org}/usage", params={"group_by": "meter"})
        ).json()
        assert by_meter["total_cost_micros"] == 2500
        assert {(g["key"], g["quantity"]) for g in by_meter["groups"]} >= {
            ("input_tokens", 100),
            ("output_tokens", 20),
        }
        by_session = (
            await client.get(f"/api/v1/orgs/{org}/usage", params={"group_by": "session"})
        ).json()
        assert str(world.session.id) in {g["key"] for g in by_session["groups"]}
        mine = (await client.get("/api/v1/me/usage", params={"group_by": "meter"})).json()
        assert mine["total_cost_micros"] == 2500
        too_long = await client.get(
            f"/api/v1/orgs/{org}/usage",
            params={"start": "2026-01-01T00:00:00Z", "end": "2026-12-01T00:00:00Z"},
        )
        assert too_long.status_code == 422
    finally:
        await client.aclose()

    member = uuid4()
    await world.sql(
        "insert into principals (id, subject_key, display_name) values (:p, :k, 'm')",
        p=member,
        k=f"m-{member}",
    )
    await world.sql(
        "insert into memberships (org_id, principal_id, role) values (:o, :p, 'member')",
        o=world.ctx.org_id,
        p=member,
    )
    client, _ = await client_for(world, AuditLog(), KillSwitch(factory), principal=member)
    try:
        assert (await client.get(f"/api/v1/orgs/{org}/usage")).status_code == 404
        own = (await client.get("/api/v1/me/usage")).json()
        assert own["total_cost_micros"] == 0 and own["groups"] == []
    finally:
        await client.aclose()
