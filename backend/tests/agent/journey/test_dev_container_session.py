# ruff: noqa: E501
"""An agent session on a real dev container: the agent's commands run in the same long-lived container the person works in,
see what the person started, and the person's own edits are recorded as theirs (DE-1, DE-9). Opt in with CODESPY_SANDBOX_IMAGE
(the universal dev image shows the most) and the schema head."""

import os

import pytest
from app.adapters.model.scripted import ScriptedTurn
from app.adapters.sandbox.devcontainer import DevContainerSandbox
from app.contracts.workspace import ExecRequestV1

from tests.agent.journey.support import build_world, call, patch_call
from tests.agent.sandbox.docker_support import IMAGE, Harness, requires_docker

pytestmark = [
    pytest.mark.sandbox,
    requires_docker,
    pytest.mark.skipif(
        os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head", reason="requires schema head"
    ),
]

PROBE = (
    "import os\n"
    "procs = []\n"
    "for pid in os.listdir('/proc'):\n"
    "    if pid.isdigit():\n"
    "        try:\n"
    "            procs.append(open(f'/proc/{pid}/cmdline').read().replace(chr(0), ' ').strip())\n"
    "        except OSError:\n"
    "            pass\n"
    "print('SLEEPER' if any(p.startswith('sleep 407') for p in procs) else 'NO-SLEEPER')\n"
    "print(open('README.md').read().strip())\n"
    "print(open('/etc/hostname').read().strip())\n"
)


async def person(sandbox, handle, *argv):
    """What the person does in their own terminal: a command in the same container, outside the agent's tools."""
    out = ""
    async for chunk in sandbox.exec(handle, ExecRequestV1(argv=argv, timeout_s=30)):
        out += chunk.text or "" if chunk.kind != "exit" else ""
    return out


async def test_the_agent_and_the_person_share_one_container_and_the_edits_are_attributed(
    factory, tmp_path
):
    harness: list[Harness] = []

    def make(snapshot, files):
        h = Harness({snapshot: files}, cls=DevContainerSandbox)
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
        # the second message: look at what the person left in the container
        ScriptedTurn(
            text="Looking at the container.",
            tool_calls=[call("c3", "run_command", argv=["python3", "-c", PROBE])],
        ),
        ScriptedTurn(text="I can see your process and your edit."),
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
        first = "".join(
            e.payload["text"]
            for e in await world.events()
            if e.type == "tool.call.output"
            and e.payload["tool_call_id"] == "c2"
            and e.payload["stream"] == "stdout"
        )
        assert first.strip() == "2"

        # the person works in the same container: a background process and a file edit made in their terminal
        workspace = await world.workspaces.open(
            world.ctx, world.session.id, world.session.repository_id, world.session.snapshot_id
        )
        await person(
            world.sandbox, workspace.handle, "sh", "-c", "nohup sleep 407 >/dev/null 2>&1 &"
        )
        await person(
            world.sandbox, workspace.handle, "sh", "-c", "echo '# edited by hand' > README.md"
        )

        await world.say("What did I leave here?", key="k2")
        await world.answer("appr-c3")
        assert [o.kind for o in await world.scheduler.drain()] == ["finished"]
        events = await world.events()
        probe = "".join(
            e.payload["text"]
            for e in events
            if e.type == "tool.call.output"
            and e.payload["tool_call_id"] == "c3"
            and e.payload["stream"] == "stdout"
        )
        lines = probe.strip().splitlines()
        assert lines[0] == "SLEEPER", (
            probe
        )  # the agent's command ran in the container where the person's process lives
        assert lines[1] == "# edited by hand", probe  # and saw the person's edit
        # one container served both: its hostname is the container id of the session's container
        containers = [c for c in (await _container_names(world.sandbox)) if c]
        assert len(containers) == 1

        rows = await world.sql(
            "select r.revision, r.author from workspace_revisions r join workspaces w on w.id = r.workspace_id where w.session_id = :s order by r.revision",
            s=world.session.id,
        )
        assert [r["author"] for r in rows] == ["agent", "user"], (
            rows
        )  # the patch is the agent's, the README edit is the person's
        assert await world.status() == "idle"
    finally:
        for h in harness:
            await h.close()


async def _container_names(sandbox):
    return list(sandbox._containers.values())
