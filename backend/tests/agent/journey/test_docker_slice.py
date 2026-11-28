"""The same slice against real containers: approve a patch, then run a command on the result."""

import os

import pytest
from app.adapters.model.scripted import ScriptedTurn

from tests.agent.journey.support import build_world, call, patch_call
from tests.agent.sandbox.docker_support import IMAGE, Harness, requires_docker

pytestmark = [
    pytest.mark.sandbox,
    requires_docker,
    pytest.mark.skipif(
        os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head", reason="requires schema head"
    ),
]


async def test_the_slice_runs_a_real_command_on_the_patched_workspace(factory, tmp_path):
    harness: list[Harness] = []

    def make(snapshot, files):
        h = Harness({snapshot: files})
        harness.append(h)
        return h.sandbox

    turns = [
        ScriptedTurn(text="Fixing.", tool_calls=[patch_call("c1")]),
        ScriptedTurn(
            text="Checking.",
            tool_calls=[
                call(
                    "c2",
                    "run_command",
                    argv=["python3", "-c", "import src.app as a; print(a.main())"],
                )
            ],
        ),
        ScriptedTurn(text="It returns 2 now."),
    ]
    try:
        world = await build_world(
            factory, tmp_path, turns, mode="act", make_sandbox=make, image=IMAGE
        )
        await world.say("Fix app.py and check it")
        await world.answer("appr-c1")
        assert [o.kind for o in await world.scheduler.drain()] == ["parked"]
        await world.answer("appr-c2")
        assert [o.kind for o in await world.scheduler.drain()] == ["finished"]
        events = await world.events()
        outputs = [e.payload for e in events if e.type == "tool.call.output"]
        output = "".join(p["text"] for p in outputs if p["stream"] == "stdout")
        # On failure, show every chunk and the event order: this test has flaked under load.
        assert output.strip() == "2", f"outputs={outputs!r} types={[e.type for e in events]!r}"
        [done] = [
            e
            for e in events
            if e.type == "tool.call.completed" and e.payload["tool_call_id"] == "c2"
        ]
        assert done.payload["status"] == "ok", done.payload
        [revision] = [e for e in events if e.type == "workspace.revision"]
        assert revision.payload["changed_paths"] == ["src/app.py"]
        assert await world.status() == "idle"
    finally:
        for h in harness:
            await h.close()
