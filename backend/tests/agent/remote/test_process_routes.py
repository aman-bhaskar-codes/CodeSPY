"""The process routes with a fake service: access rules and shapes, no database."""

from uuid import uuid4

from app.api.process_routes import register_process_routes
from app.domain.errors import InvalidTransition
from app.domain.scope import OrgRole, TenantContext
from app.ports.sandbox import SandboxUnavailable
from app.services.agent.processes import ProcessInfo
from fastapi import FastAPI, HTTPException
from starlette.testclient import TestClient


class Fake:
    def __init__(self):
        self.killed: list[int] = []
        self.fail = None

    async def list(self, ctx, session_id):
        if self.fail:
            raise self.fail
        return [ProcessInfo(7, 1, "sleep", "sleep 300")]

    async def kill(self, ctx, session_id, pid):
        if self.fail:
            raise self.fail
        self.killed.append(pid)
        return pid == 7


def _client(role=OrgRole.MEMBER, signed_in=True):
    app = FastAPI()
    fake = Fake()

    async def resource_context(request, table, session_id, *, write=False):
        if not signed_in:
            raise HTTPException(401)
        return TenantContext(org_id=uuid4(), principal_id=uuid4(), role=role)

    register_process_routes(app, fake, resource_context=resource_context)
    return TestClient(app), fake


def test_lists_and_kills():
    client, fake = _client()
    sid = uuid4()
    assert client.get(f"/api/v1/agent-sessions/{sid}/processes").json() == {
        "items": [{"pid": 7, "ppid": 1, "name": "sleep", "command": "sleep 300"}]
    }
    assert client.post(f"/api/v1/agent-sessions/{sid}/processes/7/kill").json() == {"killed": True}
    assert client.post(f"/api/v1/agent-sessions/{sid}/processes/8/kill").json() == {"killed": False}
    assert fake.killed == [7, 8]


def test_pid_one_is_never_killed_and_a_viewer_or_anonymous_gets_nothing():
    client, fake = _client()
    sid = uuid4()
    assert client.post(f"/api/v1/agent-sessions/{sid}/processes/1/kill").status_code == 422
    assert client.post(f"/api/v1/agent-sessions/{sid}/processes/0/kill").status_code == 422
    assert fake.killed == []
    for kwargs in ({"role": OrgRole.VIEWER}, {"signed_in": False}):
        other, f = _client(**kwargs)
        assert other.get(f"/api/v1/agent-sessions/{sid}/processes").status_code == 404
        assert other.post(f"/api/v1/agent-sessions/{sid}/processes/7/kill").status_code == 404
        assert f.killed == []


def test_an_ended_session_or_missing_container_is_a_conflict():
    client, fake = _client()
    sid = uuid4()
    for error in (InvalidTransition("ended"), SandboxUnavailable("down")):
        fake.fail = error
        assert client.get(f"/api/v1/agent-sessions/{sid}/processes").status_code == 409
        assert client.post(f"/api/v1/agent-sessions/{sid}/processes/7/kill").status_code == 409
