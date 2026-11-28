# ruff: noqa: E501, ASYNC110
"""Rate limits: buckets that cannot be overdrawn, a cap on running sessions, a daily cost cap."""

import asyncio
import os
from uuid import uuid4

import httpx
import pytest
from app.adapters.model.scripted import ScriptedTurn
from app.api.application import ApiSettings, ApplicationPorts, create_app
from app.domain.errors import RateLimited
from app.ports.agent_model import ModelUsage
from app.security.sessions import SessionService
from app.services.agent.limits import AgentLimits, Bucket, LimitService

from tests.agent.journey.support import LOG, build_world

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)


async def ready():
    return True


async def world_with(factory, tmp_path, turns=(), **limits):
    service = LimitService(factory, AgentLimits(**limits))
    world = await build_world(factory, tmp_path, list(turns), mode="act", limits=service)
    return world, service


async def test_a_bucket_empties_then_refills(factory, tmp_path):
    world, limits = await world_with(factory, tmp_path)
    org, who = world.ctx.org_id, world.ctx.principal_id
    bucket = Bucket(3, 20.0)  # three in a burst, twenty a second after
    for _ in range(3):
        await limits.take(org, who, "x", bucket)
    with pytest.raises(RateLimited) as refused:
        await limits.take(org, who, "x", bucket)
    assert refused.value.code == "x_rate_limited" and refused.value.retry_after >= 1
    await asyncio.sleep(0.2)
    await limits.take(org, who, "x", bucket)  # refilled


async def test_buckets_are_per_person_and_per_kind(factory, tmp_path):
    world, limits = await world_with(factory, tmp_path)
    org, who = world.ctx.org_id, world.ctx.principal_id
    slow = Bucket(1, 0.001)
    await limits.take(org, who, "a", slow)
    await limits.take(org, who, "b", slow)  # another kind
    with pytest.raises(RateLimited):
        await limits.take(org, who, "a", slow)
    other = uuid4()
    await world.sql(
        "insert into principals (id, subject_key, display_name) values (:p, :k, 'o')",
        p=other,
        k=f"o-{other}",
    )
    await world.sql(
        "insert into memberships (org_id, principal_id, role) values (:o, :p, 'member')",
        o=org,
        p=other,
    )
    await limits.take(org, other, "a", slow)  # another person


async def test_simultaneous_requests_cannot_overdraw_a_bucket(factory, tmp_path):
    world, limits = await world_with(factory, tmp_path)
    org, who = world.ctx.org_id, world.ctx.principal_id
    results = await asyncio.gather(
        *[limits.take(org, who, "race", Bucket(5, 0.001)) for _ in range(12)],
        return_exceptions=True,
    )
    assert sum(r is None for r in results) == 5
    assert all(isinstance(r, RateLimited) for r in results if r is not None)


async def test_messages_are_limited_per_person(factory, tmp_path):
    world, _ = await world_with(
        factory,
        tmp_path,
        [ScriptedTurn(text="one"), ScriptedTurn(text="two"), ScriptedTurn(text="three")],
        message=Bucket(2, 0.001),
    )
    await world.say("a", key="k1")
    await world.say("b", key="k2")
    with pytest.raises(RateLimited) as refused:
        await world.say("c", key="k3")
    assert refused.value.code == "message_rate_limited"


async def test_a_person_with_the_most_sessions_running_must_wait(factory, tmp_path):
    world, limits = await world_with(factory, tmp_path, running_sessions=1)
    org, who = world.ctx.org_id, world.ctx.principal_id
    await limits.check_running(org, who)  # nothing is running
    await world.sql(
        "update agent_sessions set status = 'running' where org_id = :o and id = :i",
        o=org,
        i=world.session.id,
    )
    with pytest.raises(RateLimited) as refused:
        await limits.check_running(org, who)
    assert refused.value.code == "too_many_running_sessions"
    await limits.check_running(org, who, world.session.id)  # that session's own run does not count


async def test_the_daily_cost_cap_stops_the_loop_and_refuses_new_work(factory, tmp_path):
    expensive = ModelUsage(1000, 100, 0, 0, 4_000_000)
    world, limits = await world_with(
        factory,
        tmp_path,
        [
            ScriptedTurn(text="reading", tool_calls=[("c1", "list_dir", "{}")], usage=expensive),
            ScriptedTurn(text="never reached"),
        ],
        daily_cost_micros=3_000_000,
    )
    await world.say("go", key="k1")
    assert await limits.spent_today(world.ctx.org_id) == 4_000_000
    codes = [e.payload["code"] for e in await world.events() if e.type == "error"]
    assert codes == ["daily_cost_limit"] and world.model.calls == 1
    assert await world.status() == "idle"
    with pytest.raises(RateLimited) as refused:
        await world.say("again", key="k2")
    assert refused.value.code == "daily_cost_limit" and refused.value.retry_after > 0


async def test_a_replayed_step_does_not_charge_twice(factory, tmp_path):
    world, limits = await world_with(
        factory, tmp_path, [ScriptedTurn(text="hello", usage=ModelUsage(10, 5, 0, 0, 1000))]
    )
    await world.say("hi", key="k1")
    assert await limits.spent_today(world.ctx.org_id) == 1000
    await limits.add_spend(world.ctx.org_id, 0)
    assert await limits.spent_today(world.ctx.org_id) == 1000


async def test_over_http_a_limit_is_a_429_with_retry_after(factory, tmp_path):
    world, _ = await world_with(
        factory, tmp_path, [ScriptedTurn(text="ok")], message=Bucket(1, 0.001)
    )
    app = create_app(
        ApiSettings(environment="test", auth_mode="local_fixture", origin="http://testserver"),
        ApplicationPorts(
            factory,
            world.store,
            world.ctx,
            readiness=ready,
            agent_event_cipher=LOG.cipher,
            agent_commands=world.commands,
        ),
    )
    issued = await SessionService(factory).issue(world.ctx.principal_id)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
        cookies={"codespy_dev": issued.token},
    ) as client:
        token = (await client.get("/api/v1/session")).json()["csrf_token"]
        headers = {"Origin": "http://testserver", "X-CSRF-Token": token}
        url = f"/api/v1/agent-sessions/{world.session.id}/messages"
        first = await client.post(
            url, json={"text": "a"}, headers={**headers, "Idempotency-Key": "m1"}
        )
        assert first.status_code == 202
        await world.scheduler.drain()
        second = await client.post(
            url, json={"text": "b"}, headers={**headers, "Idempotency-Key": "m2"}
        )
        assert second.status_code == 429
        assert (
            second.json()["code"] == "message_rate_limited" and second.json()["retryable"] is True
        )
        assert int(second.headers["retry-after"]) >= 1
