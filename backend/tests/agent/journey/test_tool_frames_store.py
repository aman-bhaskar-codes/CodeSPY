"""A tool's pictures are kept apart from the receipt, announced by count, and not tool calls."""

import os

import pytest
from app.adapters.model.scripted import ScriptedTurn
from app.contracts.agent_tools import AgentToolResultV1, ToolFrameV1
from app.services.agent.tools import workspace_tools

from tests.agent.journey.support import build_world, call

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)


async def test_frames_are_stored_apart_and_announced_by_count(factory, tmp_path, monkeypatch):
    frame = ToolFrameV1(index=0, label="1. Read the page", jpeg_base64="/9j/4AAQ")

    async def run(self, ctx, args):
        return AgentToolResultV1(status="ok", content="done", frames=(frame,))

    monkeypatch.setattr(workspace_tools.ReadFile, "run", run)
    turns = [
        ScriptedTurn(tool_calls=[call("c1", "read_file", path="src/app.py")]),
        ScriptedTurn(text="ok"),
    ]
    world = await build_world(factory, tmp_path, turns)
    await world.say("Look")
    org, sid = world.ctx.org_id, world.session.id

    done = [e for e in await world.events() if e.type == "tool.call.completed"]
    assert [e.payload["frame_count"] for e in done] == [1]
    stored = await world.journal.get(org, sid, "frames:c1", "receipt")
    assert stored is not None and stored["frames"][0]["label"] == frame.label
    receipt = await world.journal.get(org, sid, "tool:c1", "receipt")
    assert receipt is not None
    assert "frames" not in receipt["result"] and receipt["frame_count"] == 1
    assert await world.journal.count(org, sid, "tool") == 1  # the pictures are not a tool call
    assert all(
        not eid.startswith("frames:") for eid, _ in await world.journal.receipts(org, sid, "tool")
    )
