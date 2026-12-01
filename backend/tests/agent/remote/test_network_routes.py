"""The network-mode routes with a fake service: access rules, validation and conflicts (no database)."""

from uuid import uuid4

from app.api.network_routes import register_network_routes
from app.domain.errors import InvalidTransition
from app.domain.scope import OrgRole, TenantContext
from app.services.agent.network import NetworkUnavailable
from fastapi import FastAPI, HTTPException
from starlette.testclient import TestClient


class Fake:
    def __init__(self):
        self.mode = "off"
        self.fail = None

    async def current(self, ctx, session_id):
        if self.fail:
            raise self.fail
        return self.mode

    async def switch(self, ctx, session_id, mode):
        if self.fail:
            raise self.fail
        self.mode = mode
        return mode


def _client(role=OrgRole.MEMBER, signed_in=True):
    app = FastAPI()
    fake = Fake()

    async def resource_context(request, table, session_id, *, write=False):
        if not signed_in:
            raise HTTPException(401)
        return TenantContext(org_id=uuid4(), principal_id=uuid4(), role=role)

    register_network_routes(app, fake, resource_context=resource_context)
    return TestClient(app), fake


def test_the_mode_is_read_and_switched_between_the_offered_ones():
    client, fake = _client()
    url = f"/api/v1/agent-sessions/{uuid4()}/network"
    assert client.get(url).json() == {"mode": "off", "modes": ["off", "registries"]}
    assert client.put(url, json={"mode": "registries"}).json()["mode"] == "registries"
    assert fake.mode == "registries"
    assert client.put(url, json={"mode": "off"}).json()["mode"] == "off"


def test_an_unknown_or_not_yet_built_mode_and_extra_fields_are_refused():
    client, fake = _client()
    url = f"/api/v1/agent-sessions/{uuid4()}/network"
    for body in (
        {"mode": "org"},
        {"mode": "everything"},
        {"mode": ""},
        {"mode": "off", "hosts": ["evil.test"]},
        {},
    ):
        assert client.put(url, json=body).status_code == 422, body
    assert fake.mode == "off"


def test_only_a_member_with_the_terminal_capability_and_only_when_modes_exist():
    sid = uuid4()
    for kwargs in ({"role": OrgRole.VIEWER}, {"signed_in": False}):
        other, f = _client(**kwargs)
        assert other.get(f"/api/v1/agent-sessions/{sid}/network").status_code == 404
        assert (
            other.put(
                f"/api/v1/agent-sessions/{sid}/network", json={"mode": "registries"}
            ).status_code
            == 404
        )
        assert f.mode == "off"
    client, fake = _client()
    for error in (InvalidTransition("ended"), NetworkUnavailable("no modes")):
        fake.fail = error
        assert client.get(f"/api/v1/agent-sessions/{sid}/network").status_code == 409
        assert (
            client.put(
                f"/api/v1/agent-sessions/{sid}/network", json={"mode": "registries"}
            ).status_code
            == 409
        )
