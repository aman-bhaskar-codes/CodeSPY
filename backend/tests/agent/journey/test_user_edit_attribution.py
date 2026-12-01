# ruff: noqa: E501
"""A change the person makes outside the agent's tools (editor, terminal, extensions) is recorded as theirs
before the agent's next model step, not attributed to the agent's next command (DE-9)."""

import os

import pytest
from app.adapters.model.scripted import ScriptedTurn
from app.contracts.workspace import FileChangeV1

from tests.agent.journey.support import build_world, call

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)


async def revisions(world):
    return await world.sql(
        "select r.revision, r.author from workspace_revisions r join workspaces w on w.id = r.workspace_id "
        "where w.session_id = :s order by r.revision",
        s=world.session.id,
    )


async def test_an_edit_made_outside_the_tools_is_recorded_as_the_persons_before_the_next_step(
    factory, tmp_path
):
    world = await build_world(
        factory,
        tmp_path,
        [
            ScriptedTurn(text="Looking.", tool_calls=[call("c1", "read_file", path="src/app.py")]),
            ScriptedTurn(text="Done reading."),
            ScriptedTurn(text="Second turn."),
        ],
    )
    await world.say("look at the app", key="k1")
    assert await revisions(world) == []  # reading changes nothing

    # the person edits a file in the terminal or editor: the sandbox changes, no tool was involved
    workspace = await world.workspaces.open(
        world.ctx, world.session.id, world.session.repository_id, world.session.snapshot_id
    )
    await world.sandbox.write_files(
        workspace.handle,
        (
            FileChangeV1(
                op="write", path="notes.txt", content=b"written by hand\n", expected_hash=None
            ),
        ),
    )

    await world.say("and now?", key="k2")
    rows = await revisions(world)
    assert [r["author"] for r in rows] == ["user"], rows
