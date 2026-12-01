# ruff: noqa: E501
"""The capability matrix (SEC-1): who may do what, every route declared, and the routes behave as declared."""

import inspect
import os
from itertools import pairwise
from uuid import uuid4

import httpx
import pytest
from app.adapters.model.scripted import ScriptedTurn
from app.api.application import ApiSettings, ApplicationPorts, create_app
from app.domain.errors import ScopeViolation
from app.domain.scope import OrgRole, TenantContext
from app.models.phase2_tables import PHASE2_TABLES
from app.security.capabilities import (
    ROLE_CAPABILITIES,
    ROUTE_CAPABILITIES,
    Access,
    Capability,
    can,
    require,
)
from app.security.sessions import SessionService
from app.services.agent.audit import AuditLog, KillSwitch
from sqlalchemy import insert

from tests.agent.journey.support import LOG, build_world

C = Capability

# -- the matrix itself (no database) ----------------------------------------------------------------

EXPECTED = {
    "viewer": {C.REPO_READ},
    "member": {
        C.REPO_READ,
        C.REPO_WRITE,
        C.ANALYSIS_RUN,
        C.INVESTIGATION_RUN,
        C.MEMORY_REVIEW,
        C.AGENT_START,
        C.AGENT_COMMAND,
        C.AGENT_APPROVE,
        C.AGENT_EDIT_FILES,
        C.AGENT_TERMINAL,
    },
    "admin": {
        C.REPO_READ,
        C.REPO_WRITE,
        C.ANALYSIS_RUN,
        C.INVESTIGATION_RUN,
        C.MEMORY_REVIEW,
        C.AGENT_START,
        C.AGENT_COMMAND,
        C.AGENT_APPROVE,
        C.AGENT_EDIT_FILES,
        C.AGENT_TERMINAL,
        C.ORG_AUDIT_READ,
        C.ORG_KILL_SWITCH,
        C.ORG_USAGE_READ,
        C.ORG_POLICY_WRITE,
        C.ORG_MEMBERS_WRITE,
    },
}
EXPECTED["owner"] = EXPECTED["admin"] | {C.ORG_DELETE}


@pytest.mark.parametrize("role", list(OrgRole))
@pytest.mark.parametrize("capability", list(Capability))
def test_truth_table(role, capability):
    assert can(role, capability) is (capability in EXPECTED[role.value])


def test_every_role_and_capability_is_in_the_expected_table():
    assert {r.value for r in ROLE_CAPABILITIES} == set(EXPECTED)
    for role, caps in ROLE_CAPABILITIES.items():
        assert set(caps) == EXPECTED[role.value]


def test_roles_only_add_up():
    order = [OrgRole.VIEWER, OrgRole.MEMBER, OrgRole.ADMIN, OrgRole.OWNER]
    for lower, higher in pairwise(order):
        assert ROLE_CAPABILITIES[lower] < ROLE_CAPABILITIES[higher]


def test_an_unknown_role_has_nothing_and_require_refuses_like_a_missing_resource():
    assert not can("stranger", C.REPO_READ)
    ctx = TenantContext(org_id=uuid4(), principal_id=uuid4(), role=OrgRole.VIEWER)
    require(ctx, C.REPO_READ)
    with pytest.raises(ScopeViolation):
        require(ctx, C.REPO_WRITE)
    with pytest.raises(ScopeViolation):
        require("stranger", C.REPO_READ)


# -- every route is declared (needs the application, so a database for the world) -------------------

pytestmark_db = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)


async def ready():
    return True


async def full_world(factory, tmp_path, turns=()):
    audit, kill = AuditLog(), KillSwitch(factory)
    world = await build_world(factory, tmp_path, list(turns), mode="act", audit=audit, kill=kill)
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
    return world, app


def served(app):
    routes = set()
    for route in app.routes:
        methods = getattr(route, "methods", None)
        if methods is None:  # the WebSocket route
            routes.add(("WS", route.path))
            continue
        routes.update((m, route.path) for m in methods if m != "HEAD")
    return routes


@pytestmark_db
async def test_every_route_declares_its_capability_and_nothing_stale_is_declared(factory, tmp_path):
    _, app = await full_world(factory, tmp_path)
    served_now = served(app)
    undeclared = sorted(served_now - set(ROUTE_CAPABILITIES))
    assert undeclared == [], f"routes with no declared capability: {undeclared}"
    # The administrators' routes need the audit and kill-switch services; they are declared too.
    admin = {k for k, v in ROUTE_CAPABILITIES.items() if k[1].startswith("/api/v1/orgs/")}
    stale = sorted(set(ROUTE_CAPABILITIES) - served_now - admin)
    assert stale == [], f"declared routes that no longer exist: {stale}"


@pytestmark_db
async def test_the_public_list_is_short_and_known(factory, tmp_path):
    public = sorted(k for k, v in ROUTE_CAPABILITIES.items() if v is Access.PUBLIC)
    assert {p for _, p in public} == {
        "/health/live",
        "/health/ready",
        "/docs",
        "/docs/oauth2-redirect",
        "/openapi.json",
        "/redoc",
        "/api/v1/auth/github/start",
        "/api/v1/auth/github/callback",
        "/api/v1/webhooks/github",
        "/api/v1/session",
    }


@pytestmark_db
async def test_a_route_that_writes_through_the_repository_checks_declares_a_writing_capability(
    factory, tmp_path
):
    """The handlers that ask for write authority must declare a capability that carries it."""
    _, app = await full_world(factory, tmp_path)
    writing = {
        C.REPO_WRITE,
        C.ANALYSIS_RUN,
        C.INVESTIGATION_RUN,
        C.MEMORY_REVIEW,
        C.AGENT_START,
        C.AGENT_COMMAND,
        C.AGENT_APPROVE,
        C.AGENT_EDIT_FILES,
        C.AGENT_TERMINAL,  # a shell and the dev-environment gateway both change the workspace
    }
    mismatched = []
    for route in app.routes:
        methods = getattr(route, "methods", None)
        endpoint = getattr(route, "endpoint", None)
        if methods is None or endpoint is None:
            continue
        declared = ROUTE_CAPABILITIES.get(
            (sorted(m for m in methods if m != "HEAD")[0], route.path)
        )
        try:
            source = inspect.getsource(endpoint)
        except (OSError, TypeError):
            continue
        asks_for_write = "write=True" in source
        if asks_for_write and declared not in writing:
            mismatched.append((route.path, "asks for write, declared " + str(declared)))
        if declared in {C.REPO_READ} and asks_for_write:
            mismatched.append((route.path, "declared read-only but asks for write"))
    assert mismatched == []


# -- behaviour: each role against real routes -----------------------------------------------------


async def principal_with(world, role):
    who = uuid4()
    await world.sql(
        "insert into principals (id, subject_key, display_name) values (:p, :k, :n)",
        p=who,
        k=f"{role}-{who}",
        n=role,
    )
    await world.sql(
        "insert into memberships (org_id, principal_id, role) values (:o, :p, :r)",
        o=world.ctx.org_id,
        p=who,
        r=role,
    )
    async with world.factory() as s, s.begin():
        await s.execute(
            insert(PHASE2_TABLES["repository_grants"]).values(
                org_id=world.ctx.org_id,
                repository_id=world.session.repository_id,
                principal_id=who,
                permission="write",
            )
        )
    return who


async def client_as(app, factory, who):
    issued = await SessionService(factory).issue(who)
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
        cookies={"codespy_dev": issued.token},
    )
    token = (await client.get("/api/v1/session")).json()["csrf_token"]
    return client, {"Origin": "http://testserver", "X-CSRF-Token": token}


@pytestmark_db
async def test_each_role_gets_what_the_matrix_says_on_real_routes(factory, tmp_path):
    world, app = await full_world(factory, tmp_path, [ScriptedTurn(text="ok")] * 8)
    org = str(world.ctx.org_id)
    sid = str(world.session.id)
    roles = ["viewer", "member", "admin", "owner"]
    clients = {}
    try:
        for role in roles:
            clients[role] = await client_as(app, factory, await principal_with(world, role))
        snapshot = str(world.session.snapshot_id)
        repo = str(world.session.repository_id)
        own: dict[str, str] = {}

        async def call(role, capability, method, path, body=None, keyed=False):
            client, headers = clients[role]
            if keyed:
                headers = {**headers, "Idempotency-Key": uuid4().hex}
            response = await client.request(method, path, json=body, headers=headers)
            if can(role, capability):
                assert response.status_code not in (401, 403, 404), (
                    capability,
                    role,
                    response.status_code,
                    response.text[:200],
                )
            else:
                assert response.status_code == 404, (
                    capability,
                    role,
                    response.status_code,
                    response.text[:200],
                )
            return response

        for role in roles:
            await call(role, C.REPO_READ, "GET", f"/api/v1/repositories/{repo}/metadata")
            made = await call(
                role,
                C.AGENT_START,
                "POST",
                "/api/v1/agent-sessions",
                {"repository_id": repo, "snapshot_id": snapshot, "mode": "act"},
                keyed=True,
            )
            if made.status_code < 300:
                own[role] = (
                    made.json()["session_id"] if "session_id" in made.json() else made.json()["id"]
                )
            mine = own.get(role, sid)  # a viewer has none and is refused on the world's session
            await call(
                role, C.REPO_READ, "GET", f"/api/v1/agent-sessions/{mine}"
            ) if role in own else None
            await call(
                role,
                C.AGENT_COMMAND,
                "POST",
                f"/api/v1/agent-sessions/{mine}/messages",
                {"text": "hi"},
                keyed=True,
            )
            await call(
                role,
                C.AGENT_EDIT_FILES,
                "PUT",
                f"/api/v1/agent-sessions/{mine}/files",
                {"path": "notes.txt", "content": "x", "base_hash": None},
            )
            await call(role, C.ORG_AUDIT_READ, "GET", f"/api/v1/orgs/{org}/agent-audit")
            await call(role, C.ORG_KILL_SWITCH, "GET", f"/api/v1/orgs/{org}/agent-kill-switch")
            await call(role, C.ORG_USAGE_READ, "GET", f"/api/v1/orgs/{org}/usage")
    finally:
        for client, _ in clients.values():
            await client.aclose()
        await world.scheduler.drain()
