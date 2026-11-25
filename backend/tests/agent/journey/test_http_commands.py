"""The commands over HTTP: send a message, answer the approval, and watch the session's state."""

import os

import httpx
import pytest
from app.adapters.model.scripted import ScriptedTurn
from app.api.application import ApiSettings, ApplicationPorts, create_app
from app.security.sessions import SessionService

from tests.agent.journey.support import LOG, build_world, patch_call

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head (revision 0052)",
)


async def ready():
    return True


async def test_a_session_is_driven_end_to_end_through_the_http_commands(factory, tmp_path):
    turns = [
        ScriptedTurn(text="Fixing.", tool_calls=[patch_call("c1")]),
        ScriptedTurn(text="Done."),
    ]
    world = await build_world(factory, tmp_path, turns, mode="act")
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
    base = f"/api/v1/agent-sessions/{world.session.id}"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
        cookies={"codespy_dev": issued.token},
    ) as client:
        token = (await client.get("/api/v1/session")).json()["csrf_token"]
        headers = {"Origin": "http://testserver", "X-CSRF-Token": token}

        no_csrf = await client.post(
            f"{base}/messages", json={"text": "hi"}, headers={"Idempotency-Key": "m1"}
        )
        assert no_csrf.status_code == 403
        no_key = await client.post(f"{base}/messages", json={"text": "hi"}, headers=headers)
        assert no_key.status_code in (400, 422)

        sent = await client.post(
            f"{base}/messages",
            json={"text": "Change app.py"},
            headers={**headers, "Idempotency-Key": "m1"},
        )
        assert sent.status_code == 202, sent.text
        await world.scheduler.drain()
        state = (await client.get(f"{base}/state")).json()
        assert state["status"] == "waiting_approval"

        assert (
            await client.post(
                f"{base}/messages",
                json={"text": "again"},
                headers={**headers, "Idempotency-Key": "m2"},
            )
        ).status_code == 409
        unknown = await client.post(
            f"{base}/approvals/nope", json={"decision": "approved"}, headers=headers
        )
        assert unknown.status_code in (403, 404)

        answered = await client.post(
            f"{base}/approvals/appr-c1", json={"decision": "approved"}, headers=headers
        )
        assert answered.status_code == 200 and answered.json()["status"] == "approved"
        again = await client.post(
            f"{base}/approvals/appr-c1", json={"decision": "rejected"}, headers=headers
        )
        assert again.status_code == 409
        await world.scheduler.drain()
        assert (await client.get(f"{base}/state")).json()["status"] == "idle"

        mode = await client.post(f"{base}/mode", json={"mode": "plan"}, headers=headers)
        assert mode.status_code == 200
        cancelled = await client.post(f"{base}/cancel", headers=headers)
        assert cancelled.status_code == 202
        assert (await client.get(f"{base}/state")).json()["status"] == "cancelled"
        after = await client.post(f"{base}/interrupt", headers=headers)
        assert after.status_code == 409
