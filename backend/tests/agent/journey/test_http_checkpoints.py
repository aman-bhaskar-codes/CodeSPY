"""Restoring a checkpoint over HTTP: the route, its CSRF guard, and its 404 and 409 answers."""

import os

import httpx
import pytest
from app.adapters.model.scripted import ScriptedTurn
from app.adapters.sandbox.fake import ScriptedExec
from app.api.application import ApiSettings, ApplicationPorts, create_app
from app.security.sessions import SessionService
from app.services.agent.policy import PolicyV1

from tests.agent.journey.support import LOG, build_world, call, patch_call

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head (revision 0054)",
)


async def ready():
    return True


async def test_a_checkpoint_is_restored_through_the_route(factory, tmp_path):
    turns = [
        ScriptedTurn(text="Patching.", tool_calls=[patch_call("c1")]),
        ScriptedTurn(text="Building.", tool_calls=[call("c2", "run_command", argv=["build"])]),
        ScriptedTurn(text="Done."),
    ]
    world = await build_world(
        factory,
        tmp_path,
        turns,
        mode="act",
        policy=PolicyV1(auto_apply_edits=True, session_rules=("*",)),
    )
    world.sandbox.script(("build",), ScriptedExec(writes={"dist/a.js": b"x"}))
    await world.say("Fix it")
    issued = await SessionService(factory).issue(world.ctx.principal_id)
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
    base = f"/api/v1/agent-sessions/{world.session.id}/checkpoints"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
        cookies={"codespy_dev": issued.token},
    ) as client:
        token = (await client.get("/api/v1/session")).json()["csrf_token"]
        headers = {"Origin": "http://testserver", "X-CSRF-Token": token}
        body = {"restore": "files"}

        assert (await client.post(f"{base}/cp1/restore", json=body)).status_code == 403
        assert (
            await client.post(f"{base}/cp1/restore", json={"restore": "x"}, headers=headers)
        ).status_code == 422
        assert (
            await client.post(f"{base}/cp9/restore", json=body, headers=headers)
        ).status_code == 404

        await world.control.acquire(world.ctx.org_id, world.session.id)  # a loop is running
        busy = await client.post(f"{base}/cp1/restore", json=body, headers=headers)
        assert busy.status_code == 409
        await world.control.release(world.ctx.org_id, world.session.id)

        restored = await client.post(f"{base}/cp1/restore", json=body, headers=headers)
        assert restored.status_code == 202 and restored.json() == {}
        events = (
            await client.get(f"/api/v1/agent-sessions/{world.session.id}/events?after=0&limit=500")
        ).json()["items"]
        last = events[-1]
        assert last["type"] == "checkpoint.restored"
        assert last["payload"] == {"checkpoint_id": "cp1", "restore": "files"}
        assert "dist/a.js" not in await world.sandbox.file_hashes(
            (
                await world.workspaces.open(
                    world.ctx,
                    world.session.id,
                    world.session.repository_id,
                    world.session.snapshot_id,
                )
            ).handle
        )
        assert (await client.get(f"/api/v1/agent-sessions/{world.session.id}/state")).json()[
            "checkpoints"
        ] == ["cp1", "cp2"]
