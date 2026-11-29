"""Reserve before every model call, settle exactly once after it (ACC-1)."""

import asyncio
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from app.adapters.model.scripted import ScriptedTurn
from app.ports.agent_model import ModelUsage
from app.services.agent.limits import AgentLimits, LimitService
from app.services.agent.retention import RetentionService

from tests.agent.journey.support import build_world

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)

ONE_DOLLAR = 1_000_000


async def world_with(factory, tmp_path, turns=(), **limits):
    service = LimitService(factory, AgentLimits(**limits))
    world = await build_world(factory, tmp_path, list(turns), mode="act", limits=service)
    return world, service


async def rows(world):
    return await world.sql(
        "select effect_id, state, reserved_micros, settled_micros from agent_spend_reservations "
        "where org_id = :o order by effect_id",
        o=world.ctx.org_id,
    )


async def test_two_sessions_race_for_the_last_dollar_and_one_wins(factory, tmp_path):
    world, limits = await world_with(factory, tmp_path, daily_cost_micros=ONE_DOLLAR)
    org = world.ctx.org_id
    other = uuid4()
    results = await asyncio.gather(
        limits.reserve(org, world.session.id, "model:1:0", ONE_DOLLAR),
        limits.reserve(org, other, "model:1:0", ONE_DOLLAR),
    )
    assert sorted(results) == [False, True]


async def test_a_reservation_counts_against_the_cap_until_it_is_settled_or_released(
    factory, tmp_path
):
    world, limits = await world_with(factory, tmp_path, daily_cost_micros=ONE_DOLLAR)
    org, sid = world.ctx.org_id, world.session.id
    assert await limits.reserve(org, sid, "a", 600_000)
    assert not await limits.reserve(org, sid, "b", 600_000)  # the first is still open
    assert await limits.release(org, sid, "a")
    assert await limits.reserve(org, sid, "b", 600_000)
    assert await limits.settle(org, sid, "b", 100_000)
    assert await limits.spent_today(org) == 100_000
    assert await limits.reserve(org, sid, "c", 800_000)  # the unused part of "b" is free again


async def test_replaying_a_settled_effect_changes_nothing(factory, tmp_path):
    world, limits = await world_with(factory, tmp_path)
    org, sid = world.ctx.org_id, world.session.id
    assert await limits.reserve(org, sid, "a", 5000)
    assert await limits.settle(org, sid, "a", 1000)
    assert await limits.reserve(org, sid, "a", 5000)  # a replay says yes without taking more
    assert not await limits.settle(org, sid, "a", 1000)  # and a second settlement does nothing
    assert not await limits.release(org, sid, "a")
    assert await limits.spent_today(org) == 1000
    assert [r["state"] for r in await rows(world)] == ["settled"]


async def test_a_settlement_without_a_reservation_charges_nothing(factory, tmp_path):
    world, limits = await world_with(factory, tmp_path)
    assert not await limits.settle(world.ctx.org_id, world.session.id, "old", 1000)
    assert await limits.spent_today(world.ctx.org_id) == 0


async def test_the_session_cap_works_like_the_organisation_cap(factory, tmp_path):
    world, limits = await world_with(factory, tmp_path)
    org, sid = world.ctx.org_id, world.session.id
    assert await limits.reserve(org, sid, "a", 700_000, session_cap_micros=ONE_DOLLAR)
    assert not await limits.reserve(org, sid, "b", 400_000, session_cap_micros=ONE_DOLLAR)
    assert await limits.settle(org, sid, "a", 200_000)
    assert await limits.reserve(org, sid, "b", 400_000, session_cap_micros=ONE_DOLLAR)


async def test_a_turn_reserves_then_settles_once_per_call(factory, tmp_path):
    world, limits = await world_with(
        factory, tmp_path, [ScriptedTurn(text="hi", usage=ModelUsage(10, 5, 0, 0, 1500))]
    )
    await world.say("hello", key="k1")
    [row] = await rows(world)
    assert row["state"] == "settled" and row["settled_micros"] == 1500
    assert row["reserved_micros"] > 1500  # the estimate was an upper bound
    assert await limits.spent_today(world.ctx.org_id) == 1500


async def test_a_refused_reservation_stops_the_turn_with_cost_limit(factory, tmp_path):
    world, _ = await world_with(
        factory, tmp_path, [ScriptedTurn(text="never")], daily_cost_micros=1000
    )
    await world.say("hello", key="k1")
    errors = [e.payload for e in await world.events() if e.type == "error"]
    assert [e["code"] for e in errors] == ["cost_limit"]
    assert world.model.calls == 0 and await world.status() == "idle"
    assert await rows(world) == []


async def test_a_call_that_never_started_gives_its_reservation_back(factory, tmp_path):
    from app.ports.agent_model import ModelUnavailable

    world, limits = await world_with(
        factory,
        tmp_path,
        [ScriptedTurn(fail=ModelUnavailable("model_unavailable", True))],
    )
    await world.say("hello", key="k1")
    assert [r["state"] for r in await rows(world)] == ["released"]
    assert await limits.spent_today(world.ctx.org_id) == 0


async def test_after_a_crash_before_the_receipt_the_replay_settles_once(factory, tmp_path):
    world, limits = await world_with(
        factory, tmp_path, [ScriptedTurn(text="hi", usage=ModelUsage(10, 5, 0, 0, 1500))]
    )
    org, sid = world.ctx.org_id, world.session.id
    # The first attempt reserved, then the worker died before the receipt.
    assert await limits.reserve(org, sid, "model:1:0", 9000)
    await world.say("hello", key="k1")  # the resumed run asks again (a replay) and is allowed
    assert [(r["state"], r["settled_micros"]) for r in await rows(world)] == [("settled", 1500)]
    assert await limits.spent_today(org) == 1500


async def test_after_a_crash_between_the_receipt_and_the_settlement_it_settles_on_resume(
    factory, tmp_path
):
    world, limits = await world_with(
        factory, tmp_path, [ScriptedTurn(text="hi", usage=ModelUsage(10, 5, 0, 0, 1500))]
    )
    org, sid = world.ctx.org_id, world.session.id
    await world.say("hello", key="k1")
    # Rewind the settlement: the receipt is in the journal, the reservation is still open.
    await world.sql(
        "update agent_spend_reservations set state='reserved', settled_micros=null where org_id=:o",
        o=org,
    )
    await world.sql("update agent_daily_spend set cost_micros = 0 where org_id = :o", o=org)
    await limits.settle(org, sid, "model:1:0", 1500)  # what the runner does on a replayed receipt
    assert await limits.spent_today(org) == 1500
    assert not await limits.settle(org, sid, "model:1:0", 1500)
    assert await limits.spent_today(org) == 1500


async def test_the_sweep_settles_stale_reservations_with_a_receipt_and_releases_the_rest(
    factory, tmp_path
):
    world, limits = await world_with(
        factory, tmp_path, [ScriptedTurn(text="hi", usage=ModelUsage(10, 5, 0, 0, 1500))]
    )
    org, sid = world.ctx.org_id, world.session.id
    await world.say("hello", key="k1")
    await world.sql(
        "update agent_spend_reservations set state='reserved', settled_micros=null, "
        "created_at = clock_timestamp() - interval '2 hours' where org_id = :o",
        o=org,
    )
    await world.sql("update agent_daily_spend set cost_micros = 0 where org_id = :o", o=org)
    assert await limits.reserve(org, sid, "model:9:9", 5000)
    await world.sql(
        "update agent_spend_reservations set created_at = clock_timestamp() - interval '2 hours' "
        "where org_id = :o and effect_id = 'model:9:9'",
        o=org,
    )
    sweep = RetentionService(factory, limits=limits, journal=world.deps.journal)
    assert await sweep.sweep_reservations(datetime.now(UTC) + timedelta(seconds=1)) == 2
    states = {r["effect_id"]: r["state"] for r in await rows(world)}
    assert states == {"model:1:0": "settled", "model:9:9": "released"}
    assert await limits.spent_today(org) == 1500
