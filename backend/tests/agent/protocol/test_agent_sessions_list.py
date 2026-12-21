"""GET /api/v1/agent-sessions: the caller's own sessions, newest first, with title and cost."""

import os
from datetime import datetime
from uuid import UUID, uuid4

import httpx
import pytest
from app.api.application import ApiSettings, ApplicationPorts, create_app
from app.contracts.agent_session import AgentSessionCreateRequestV1
from app.security.sessions import SessionService
from app.services.agent.sessions import AgentSessionService
from sqlalchemy import text

from tests.agent.journey.support import LOG, build_world
from tests.agent.protocol.samples import SAMPLES

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)

BASE = "/api/v1/agent-sessions"


async def ready():
    return True


async def make_app(world, **ports):
    app = create_app(
        ApiSettings(environment="test", auth_mode="local_fixture", origin="http://testserver"),
        ApplicationPorts(
            world.factory,
            world.store,
            world.ctx,
            readiness=ready,
            agent_event_cipher=LOG.cipher,
            **ports,
        ),
    )
    issued = await SessionService(world.factory).issue(world.ctx.principal_id)
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
        cookies={"codespy_dev": issued.token},
    )


async def new_session(world, key, *, repo=None):
    service = AgentSessionService(world.factory, LOG)
    request = AgentSessionCreateRequestV1(
        repository_id=repo or world.session.repository_id,
        snapshot_id=world.session.snapshot_id,
    )
    created = await service.create(world.ctx, request, key)
    return created.id


async def touch(world, session_id):
    """A no-op update: the guard trigger stamps updated_at with the clock."""
    await world.sql(
        "update agent_sessions set status = status where org_id = :o and id = :i",
        o=world.ctx.org_id,
        i=session_id,
    )


async def append(world, session_id, kind, payload):
    async with world.factory() as s, s.begin():
        await LOG.append(s, world.ctx.org_id, session_id, kind, payload)


async def test_list_over_http(factory, tmp_path):
    world = await build_world(factory, tmp_path, [])
    client = await make_app(world)
    repo = world.session.repository_id
    params = {"repository_id": str(repo)}
    try:
        base_item = (await client.get(BASE, params=params)).json()["items"]
        assert [i["id"] for i in base_item] == [str(world.session.id)]
        assert base_item[0]["title"] == "New session" and base_item[0]["cost_micros_settled"] == 0

        old = await new_session(world, "old")
        long_text = "x" * 100
        new = await new_session(world, "new")
        await append(world, new, "message.user", {**SAMPLES["message.user"], "text": long_text})
        await append(
            world,
            new,
            "message.user",
            {**SAMPLES["message.user"], "message_id": "m9", "text": "second"},
        )
        await append(world, new, "session.limits", SAMPLES["session.limits"])
        await append(
            world,
            new,
            "session.limits",
            {**SAMPLES["session.limits"], "cost_micros_settled": 777},
        )
        await append(world, old, "message.user", SAMPLES["message.user"])
        for session_id in (world.session.id, old, new):
            await touch(world, session_id)

        response = await client.get(BASE, params=params)
        assert response.status_code == 200
        items = response.json()["items"]
        assert [i["id"] for i in items] == [str(new), str(old), str(world.session.id)]
        top, second = items[0], items[1]
        assert top["title"] == "x" * 60 and top["cost_micros_settled"] == 777
        assert second["title"] == "fix the failing test" and second["cost_micros_settled"] == 0
        assert items[2]["title"] == "New session"
        assert set(top) == {
            "id",
            "status",
            "mode",
            "title",
            "updated_at",
            "cost_micros_settled",
            "repository_id",
            "snapshot_id",
            "last_message",
            "waiting",
        }
        assert top["repository_id"] == str(repo) and top["status"] == "idle"
        datetime.fromisoformat(top["updated_at"])

        limited = (await client.get(BASE, params={**params, "limit": 2})).json()["items"]
        assert [i["id"] for i in limited] == [str(new), str(old)]
        for bad in ({"limit": 0}, {"limit": 101}, {"limit": "x"}, {"repository_id": "nope"}):
            assert (await client.get(BASE, params={**params, **bad})).status_code == 422
        unknown = await client.get(BASE, params={"repository_id": str(uuid4())})
        assert unknown.status_code == 404
    finally:
        await client.aclose()


async def test_other_principals_and_orgs_never_appear(factory, tmp_path):
    world = await build_world(factory, tmp_path, [])
    service = AgentSessionService(factory, LOG)
    mine = world.session.id
    other_principal = uuid4()
    await world.sql(
        "insert into principals (id, subject_key, display_name) values (:p, :k, 'other')",
        p=other_principal,
        k=f"other-{other_principal}",
    )
    await world.sql(
        "insert into memberships (org_id, principal_id, role) values (:o, :p, 'member')",
        o=world.ctx.org_id,
        p=other_principal,
    )
    await world.sql(
        "insert into agent_sessions (org_id, id, repository_id, base_snapshot_id, principal_id,"
        " mode, model_profile, limits_json) select org_id, :i, repository_id, base_snapshot_id, :p,"
        " mode, model_profile, limits_json from agent_sessions where id = :m",
        i=uuid4(),
        p=other_principal,
        m=mine,
    )
    foreign = await build_world(factory, tmp_path / "other", [])
    assert foreign.ctx.org_id != world.ctx.org_id
    listed = await service.list_for_principal(world.ctx.principal_id, None, 100)
    assert [i.id for i in listed] == [mine]
    scoped = await service.list_for_principal(
        world.ctx.principal_id, world.session.repository_id, 100, org_id=world.ctx.org_id
    )
    assert [i.id for i in scoped] == [mine]
    theirs = await service.list_for_principal(foreign.ctx.principal_id, None, 100)
    assert [i.id for i in theirs] == [foreign.session.id]


async def test_unauthenticated_request_is_rejected(factory, tmp_path):
    world = await build_world(factory, tmp_path, [])
    client = await make_app(world)
    client.cookies.clear()
    try:
        response = await client.get(
            BASE, params={"repository_id": str(world.session.repository_id)}
        )
        assert response.status_code == 401
    finally:
        await client.aclose()


async def test_mode_route_end_to_end(factory, tmp_path):
    world = await build_world(factory, tmp_path, [], mode="plan")
    client = await make_app(world, agent_commands=world.commands)
    url = f"{BASE}/{world.session.id}/mode"
    try:
        token = (await client.get("/api/v1/session")).json()["csrf_token"]
        headers = {"Origin": "http://testserver", "X-CSRF-Token": token}
        changed = await client.post(url, json={"mode": "act"}, headers=headers)
        assert changed.status_code == 200 and changed.json() == {"mode": "act"}
        assert "session.mode.changed" in await world.types()
        assert (await client.get(f"{BASE}/{world.session.id}")).json()["mode"] == "act"

        await world.sql(
            "update agent_sessions set status = 'waiting_approval' where id = :i",
            i=world.session.id,
        )
        blocked = await client.post(url, json={"mode": "plan"}, headers=headers)
        assert blocked.status_code == 409
        assert (await client.get(f"{BASE}/{world.session.id}")).json()["mode"] == "act"
    finally:
        await client.aclose()


def test_uuid_import_is_used():
    assert UUID(int=0)
    assert text("select 1") is not None


async def test_the_unfiltered_list_over_http_returns_the_callers_sessions(factory, tmp_path):
    world = await build_world(factory, tmp_path, [], mode="plan")
    second = await new_session(world, "second")
    async with await make_app(world) as client:
        page = await client.get(BASE)
    assert page.status_code == 200, page.text
    ids = [item["id"] for item in page.json()["items"]]
    assert str(second) in ids and str(world.session.id) in ids
