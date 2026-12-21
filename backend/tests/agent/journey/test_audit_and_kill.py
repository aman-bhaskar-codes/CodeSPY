# ruff: noqa: E501, ASYNC110
"""The audit trail (a hash chain the database protects) and the kill switch (stops a running session)."""

import asyncio
import os
from uuid import uuid4

import httpx
import pytest
from app.adapters.model.scripted import ScriptedTurn
from app.api.application import ApiSettings, ApplicationPorts, create_app
from app.domain.errors import KillSwitchEngaged
from app.security.sessions import SessionService
from app.services.agent.audit import AuditLog, KillSwitch
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.agent.journey.support import LOG, build_world, patch_call

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)


async def ready():
    return True


async def world_with(factory, tmp_path, turns=(), **kw):
    audit, kill = AuditLog(), KillSwitch(factory)
    world = await build_world(
        factory, tmp_path, list(turns), mode="act", audit=audit, kill=kill, **kw
    )
    return world, audit, kill


async def entries(world, audit):
    async with world.factory() as s, s.begin():
        return await audit.read(s, world.ctx.org_id, 0, 500)


async def test_entries_chain_and_verify(factory, tmp_path):
    world, audit, _ = await world_with(factory, tmp_path)
    async with world.factory() as s, s.begin():
        for i in range(3):
            await audit.append(s, world.ctx.org_id, "test.event", f"s{i}", {"n": i})
    found = await entries(world, audit)
    assert [e.kind for e in found][-3:] == ["test.event"] * 3
    assert [e.seq for e in found] == list(range(1, len(found) + 1))  # session.created came first
    result = await audit.verify(world.factory, world.ctx.org_id)
    assert result.ok and result.checked == len(found)


async def test_the_database_refuses_a_fork_an_edit_and_a_delete(factory, tmp_path):
    world, audit, _ = await world_with(factory, tmp_path)
    org = world.ctx.org_id
    for statement in (
        "update agent_audit_events set detail = '{}' where org_id = :o",
        "delete from agent_audit_events where org_id = :o",
    ):
        with pytest.raises(DBAPIError):
            await world.sql(statement, o=org)
    # A row that does not continue the chain is refused whoever inserts it.
    with pytest.raises(DBAPIError):
        await world.sql(
            "insert into agent_audit_events (org_id, seq, kind, subject, detail, prev_hash, event_hash, at)"
            " values (:o, 99, 'x', 's', '{}', :h, :h, now())",
            o=org,
            h="a" * 64,
        )
    assert (await audit.verify(world.factory, org)).ok


async def test_tampering_by_someone_who_can_switch_off_the_triggers_is_found(factory, tmp_path):
    world, audit, _ = await world_with(factory, tmp_path)
    async with world.factory() as s, s.begin():
        await audit.append(s, world.ctx.org_id, "test.event", "a", {"v": 1})
        await audit.append(s, world.ctx.org_id, "test.event", "b", {"v": 2})
    # Only the schema owner can do this, which is the point: it is detectable.
    async with world.factory() as s, s.begin():
        try:
            await s.execute(text("alter table agent_audit_events disable trigger user"))
        except DBAPIError:
            pytest.skip("the test role does not own the table")
        await s.execute(
            text(
                "update agent_audit_events set detail = replace(detail, '1', '7') where org_id = :o and subject = 'a'"
            ),
            {"o": world.ctx.org_id},
        )
        await s.execute(text("alter table agent_audit_events enable trigger user"))
    result = await audit.verify(world.factory, world.ctx.org_id)
    assert not result.ok and result.broken_at is not None


async def test_a_session_and_an_approval_leave_entries_without_any_content(factory, tmp_path):
    world, audit, _ = await world_with(
        factory,
        tmp_path,
        [ScriptedTurn(text="x", tool_calls=[patch_call("c1")]), ScriptedTurn(text="done")],
    )
    await world.say("please change the file", key="k1")
    pending = await world.approvals.pending(world.ctx.org_id, world.session.id)
    assert pending
    await world.answer(pending[0].approval_id)
    await world.scheduler.drain()
    kinds = [e.kind for e in await entries(world, audit)]
    assert kinds[0] == "session.created" and "approval.decided" in kinds
    everything = " ".join(str(e.detail) + e.subject for e in await entries(world, audit))
    assert "please change the file" not in everything and "return 2" not in everything


async def test_while_a_switch_is_engaged_no_message_starts_and_release_allows_it(factory, tmp_path):
    world, audit, kill = await world_with(factory, tmp_path, [ScriptedTurn(text="hello")])
    async with world.factory() as s, s.begin():
        await kill.set(s, world.ctx.org_id, True, "incident", world.ctx.principal_id, audit)
    with pytest.raises(KillSwitchEngaged):
        await world.say("hi", key="k1")
    async with world.factory() as s, s.begin():
        await kill.set(s, world.ctx.org_id, False, "", world.ctx.principal_id, audit)
    await world.say("hi", key="k2")
    assert (await world.status()) == "idle"
    kinds = [e.kind for e in await entries(world, audit)]
    assert "kill_switch.engaged" in kinds and "kill_switch.released" in kinds


async def test_kill_switch_stops_an_active_model_stream_and_session_can_resume(factory, tmp_path):
    slow = ScriptedTurn(text="working", tool_calls=[("c1", "list_dir", "{}")], delay_s=30)
    world, audit, kill = await world_with(
        factory, tmp_path, [slow, ScriptedTurn(text="never reached"), ScriptedTurn(text="resumed")]
    )
    await world.commands.send_message(world.ctx, world.session.id, "go", request_key="k1")
    async with asyncio.timeout(10):
        while world.model.calls < 1:  # wait until the first model call is really in progress
            await asyncio.sleep(0.02)
    async with world.factory() as s, s.begin():
        await kill.set(s, None, True, "global incident", None)  # the global switch
    await asyncio.wait_for(world.scheduler.drain(), timeout=5)
    assert await world.status() == "interrupted"
    events = await world.events()
    stopped = [e for e in events if e.type == "error" and e.payload["code"] == "kill_switch"]
    assert len(stopped) == 1 and "global incident" in stopped[0].payload["message"]
    assert world.model.calls == 1  # no second model call
    assert "session.stopped_by_kill_switch" in [e.kind for e in await entries(world, audit)]


async def test_another_organisations_switch_does_not_stop_this_one(factory, tmp_path):
    world, _audit, kill = await world_with(factory, tmp_path, [ScriptedTurn(text="fine")])
    async with world.factory() as s, s.begin():
        # Another organisation's id: the foreign key is not on the switch table.
        await kill.set(s, uuid4(), True, "elsewhere", None)
    await world.say("hi", key="k1")
    assert await world.status() == "idle"


async def client_for(world, audit, kill, principal=None):
    app = create_app(
        ApiSettings(environment="test", auth_mode="local_fixture", origin="http://testserver"),
        ApplicationPorts(
            world.factory,
            world.store,
            world.ctx,
            readiness=ready,
            agent_event_cipher=LOG.cipher,
            agent_commands=world.commands,
        ),
    )
    issued = await SessionService(world.factory).issue(principal or world.ctx.principal_id)
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
        cookies={"codespy_dev": issued.token},
    )
    token = (await client.get("/api/v1/session")).json()["csrf_token"]
    return client, {"Origin": "http://testserver", "X-CSRF-Token": token}


async def test_administrators_read_the_trail_and_throw_the_switch_others_get_404(factory, tmp_path):
    world, audit, kill = await world_with(factory, tmp_path)
    org = str(world.ctx.org_id)
    client, headers = await client_for(world, audit, kill)
    try:
        listed = await client.get(f"/api/v1/orgs/{org}/agent-audit")
        assert listed.status_code == 200 and listed.json()["items"][0]["kind"] == "session.created"
        verified = (await client.get(f"/api/v1/orgs/{org}/agent-audit/verify")).json()
        assert verified["ok"] is True and verified["checked"] >= 1
        assert (await client.get(f"/api/v1/orgs/{org}/agent-kill-switch")).json()[
            "engaged"
        ] is False
        thrown = await client.put(
            f"/api/v1/orgs/{org}/agent-kill-switch",
            json={"engaged": True, "reason": "stop everything"},
            headers=headers,
        )
        assert thrown.status_code == 200
        state = (await client.get(f"/api/v1/orgs/{org}/agent-kill-switch")).json()
        assert state == {"engaged": True, "reason": "stop everything"}
        refused = await client.post(
            f"/api/v1/agent-sessions/{world.session.id}/messages",
            json={"text": "hi"},
            headers={**headers, "Idempotency-Key": "m1"},
        )
        assert refused.status_code == 503 and refused.json()["code"] == "kill_switch_engaged"
        kinds = [
            e["kind"] for e in (await client.get(f"/api/v1/orgs/{org}/agent-audit")).json()["items"]
        ]
        assert "kill_switch.engaged" in kinds
        assert (await client.get(f"/api/v1/orgs/{uuid4()}/agent-audit")).status_code == 404
        assert (
            await client.get(f"/api/v1/orgs/{org}/agent-audit", params={"limit": 0})
        ).status_code == 422
    finally:
        await client.aclose()


async def test_a_member_who_is_not_an_admin_cannot_use_them(factory, tmp_path):
    world, audit, kill = await world_with(factory, tmp_path)
    member = uuid4()
    await world.sql(
        "insert into principals (id, subject_key, display_name) values (:p, :k, 'member')",
        p=member,
        k=f"member-{member}",
    )
    await world.sql(
        "insert into memberships (org_id, principal_id, role) values (:o, :p, 'member')",
        o=world.ctx.org_id,
        p=member,
    )
    client, headers = await client_for(world, audit, kill, principal=member)
    org = str(world.ctx.org_id)
    try:
        assert (await client.get(f"/api/v1/orgs/{org}/agent-audit")).status_code == 404
        put = await client.put(
            f"/api/v1/orgs/{org}/agent-kill-switch", json={"engaged": True}, headers=headers
        )
        assert put.status_code == 404
        assert (await kill.reason(world.ctx.org_id)) is None
    finally:
        await client.aclose()
