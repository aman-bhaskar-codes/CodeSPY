# ruff: noqa: E501
"""A patch answered with some of its hunks: only those are applied, the model is told, the record says so."""

import hashlib
import os

import pytest
from app.adapters.model.scripted import ScriptedTurn
from app.domain.errors import InvalidTransition

from tests.agent.journey.support import build_world, call

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head (revision 0053)",
)

BIG = "".join(f"line {i}\n" for i in range(1, 61))
OTHER = "alpha\nbeta\ngamma\n"
FILES = {"a.txt": BIG.encode(), "b.txt": OTHER.encode()}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def edit(path, search, replace):
    return {"path": path, "expected_hash": sha(FILES[path]), "search": search, "replace": replace}


def patch(call_id="c1"):
    return call(
        call_id,
        "apply_patch",
        edits=[
            edit("a.txt", "line 3\n", "LINE 3\n"),
            edit("a.txt", "line 30\n", "LINE 30\n"),
            edit("a.txt", "line 55\n", "LINE 55\n"),
            edit("b.txt", "beta\n", "BETA\n"),
        ],
    )


async def start(factory, tmp_path):
    turns = [ScriptedTurn(text="Editing.", tool_calls=[patch()]), ScriptedTurn(text="Done.")]
    world = await build_world(factory, tmp_path, turns, mode="act", files=FILES)
    await world.say("Change the files")
    handle = (
        await world.workspaces.open(
            world.ctx, world.session.id, world.session.repository_id, world.session.snapshot_id
        )
    ).handle
    return world, handle


async def text(world, handle, path):
    return (await world.sandbox.read_bytes(handle, path)).decode()


async def test_the_patch_is_proposed_with_a_unique_id_for_every_hunk(factory, tmp_path):
    world, _ = await start(factory, tmp_path)
    proposed = next(e for e in await world.events() if e.type == "diff.proposed").payload
    assert [h["hunk_id"] for f in proposed["files"] for h in f["hunks"]] == ["h1", "h2", "h3", "h4"]


async def test_only_the_chosen_hunks_are_applied_and_the_model_is_told(factory, tmp_path):
    world, handle = await start(factory, tmp_path)
    await world.commands.decide_patch(world.ctx, world.session.id, "c1", "apply", ["h1", "h3"])
    assert [o.kind for o in await world.scheduler.drain()] == ["finished"]
    a = await text(world, handle, "a.txt")
    assert "LINE 3\n" in a and "LINE 55\n" in a and "LINE 30" not in a and "line 30\n" in a
    assert await text(world, handle, "b.txt") == OTHER
    events = await world.events()
    [decided] = [e for e in events if e.type == "diff.decided"]
    assert decided.payload["decision"] == "partially_applied"
    assert decided.payload["hunks_applied"] == ["h1", "h3"]
    [revision] = [e for e in events if e.type == "workspace.revision"]
    assert revision.payload["changed_paths"] == ["a.txt"]
    told = next(m for m in world.model.requests[-1].messages if m.role == "tool").text
    assert told.startswith("Only 2 of 4 hunks were applied") and "h2, h4" in told
    [row] = await world.sql("SELECT hunks_json, status FROM agent_approvals")
    assert row["hunks_json"] == ["h1", "h3"] and row["status"] == "approved"


async def test_applying_without_a_choice_applies_the_whole_patch(factory, tmp_path):
    world, handle = await start(factory, tmp_path)
    await world.commands.decide_patch(world.ctx, world.session.id, "c1", "apply")
    await world.scheduler.drain()
    assert "BETA" in await text(world, handle, "b.txt") and "LINE 30" in await text(
        world, handle, "a.txt"
    )
    [decided] = [e for e in await world.events() if e.type == "diff.decided"]
    assert decided.payload["decision"] == "applied" and len(decided.payload["hunks_applied"]) == 4
    [row] = await world.sql("SELECT hunks_json FROM agent_approvals")
    assert row["hunks_json"] is None


async def test_choosing_every_hunk_is_the_whole_patch(factory, tmp_path):
    world, handle = await start(factory, tmp_path)
    await world.commands.decide_patch(
        world.ctx, world.session.id, "c1", "apply", ["h4", "h3", "h2", "h1"]
    )
    await world.scheduler.drain()
    [decided] = [e for e in await world.events() if e.type == "diff.decided"]
    assert decided.payload["decision"] == "applied"
    assert "BETA" in await text(world, handle, "b.txt")


async def test_a_choice_that_names_no_hunk_of_the_patch_changes_nothing(factory, tmp_path):
    world, handle = await start(factory, tmp_path)
    await world.commands.decide_patch(world.ctx, world.session.id, "c1", "apply", ["h99"])
    assert [o.kind for o in await world.scheduler.drain()] == ["finished"]
    assert await text(world, handle, "a.txt") == BIG and await text(world, handle, "b.txt") == OTHER
    [decided] = [e for e in await world.events() if e.type == "diff.decided"]
    assert decided.payload["decision"] == "rejected"
    told = next(m for m in world.model.requests[-1].messages if m.role == "tool").text
    assert told.startswith("[invalid] ") and "Nothing was changed" in told
    assert not [e for e in await world.events() if e.type == "workspace.revision"]


async def test_rejecting_through_the_patch_route_ignores_any_hunks(factory, tmp_path):
    world, handle = await start(factory, tmp_path)
    await world.commands.decide_patch(world.ctx, world.session.id, "c1", "reject", ["h1"])
    await world.scheduler.drain()
    assert await text(world, handle, "a.txt") == BIG
    told = next(m for m in world.model.requests[-1].messages if m.role == "tool").text
    assert told.startswith("[denied] ")
    [row] = await world.sql("SELECT hunks_json, status FROM agent_approvals")
    assert row["hunks_json"] is None and row["status"] == "rejected"


async def test_a_patch_that_is_not_waiting_cannot_be_decided(factory, tmp_path):
    world, _ = await start(factory, tmp_path)
    with pytest.raises(InvalidTransition):
        await world.commands.decide_patch(world.ctx, world.session.id, "nope", "apply")
    await world.commands.decide_patch(world.ctx, world.session.id, "c1", "apply", ["h1"])
    with pytest.raises(InvalidTransition):  # already answered
        await world.commands.decide_patch(world.ctx, world.session.id, "c1", "apply", ["h2"])


async def test_hunks_are_refused_for_an_approval_that_is_not_a_patch(factory, tmp_path):
    turns = [
        ScriptedTurn(text="Tests.", tool_calls=[call("c1", "run_command", argv=["build"])]),
        ScriptedTurn(text="ok"),
    ]
    world = await build_world(factory, tmp_path, turns, mode="act", files=FILES)
    await world.say("run the tests")
    with pytest.raises(InvalidTransition):
        await world.commands.resolve_approval(
            world.ctx, world.session.id, "appr-c1", "approved", hunks=["h1"]
        )


async def test_the_database_refuses_hunks_on_a_command_approval_and_oversized_lists(
    factory, tmp_path
):
    turns = [ScriptedTurn(text="Tests.", tool_calls=[call("c1", "run_command", argv=["build"])])]
    world = await build_world(factory, tmp_path, turns, mode="act", files=FILES)
    await world.say("run the tests")
    with pytest.raises(Exception):  # noqa: B017 - the constraint refuses it
        await world.sql("UPDATE agent_approvals SET hunks_json='[\"h1\"]'::jsonb")
    with pytest.raises(Exception):  # noqa: B017
        await world.sql("UPDATE agent_approvals SET hunks_json='{}'::jsonb")
