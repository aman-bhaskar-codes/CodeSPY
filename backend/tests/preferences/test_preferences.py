"""Workbench settings and keybindings stored per person: validation, revisions and isolation."""

import os
from uuid import uuid4

import httpx
import pytest
from app.adapters.model.scripted import ScriptedTurn
from app.api.application import ApiSettings, ApplicationPorts, create_app
from app.contracts.preferences import PreferenceRefused, strip_jsonc, validate_preference
from app.security.sessions import SessionService

from tests.agent.journey.support import LOG, build_world

# --- validation (no database) -----------------------------------------------------------------


def test_comments_and_trailing_commas_are_read_but_not_inside_strings():
    text = '{\n // note\n "a": "x // not a comment", /* block */ "b": [1, 2,],\n}'
    import json

    assert json.loads(strip_jsonc(text)) == {"a": "x // not a comment", "b": [1, 2]}


def test_good_settings_and_keybindings_pass():
    validate_preference(
        "settings", '{ "editor.fontSize": 14, "[python]": {"editor.tabSize": 4} } // ok'
    )
    validate_preference("settings", "")
    validate_preference("keybindings", '[{"key": "ctrl+k", "command": "x", "when": "editorFocus"}]')
    validate_preference("keybindings", "// none\n[]")


@pytest.mark.parametrize(
    ("kind", "content"),
    [
        ("settings", "[1]"),
        ("settings", "not json"),
        ("settings", '{"github.token": "x"}'),
        ("settings", '{"api_key": 1}'),
        ("settings", '{"a": {"b": {"c": {"d": {"e": {"f": {"g": 1}}}}}}}'),
        ("settings", '{"bad key\\n": 1}'),
        ("settings", '{"a": "' + "x" * 5000 + '"}'),
        ("settings", "x\x00"),
        ("keybindings", '{"key": "a"}'),
        ("keybindings", '["a"]'),
        ("keybindings", "/* open"),
    ],
)
def test_bad_content_is_refused(kind, content):
    with pytest.raises(PreferenceRefused):
        validate_preference(kind, content)


def test_a_file_over_the_size_limit_is_refused():
    with pytest.raises(PreferenceRefused):
        validate_preference("settings", '{"a": 1} ' + " " * 70000)


# --- the routes -------------------------------------------------------------------------------

pytestmark_db = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)


async def ready():
    return True


class Client:
    def __init__(self, client, headers):
        self.client, self.headers = client, headers

    async def get(self, kind):
        return await self.client.get(f"/api/v1/me/{kind}")

    async def put(self, kind, content, base):
        return await self.client.put(
            f"/api/v1/me/{kind}",
            json={"content": content, "base_revision": base},
            headers=self.headers,
        )


@pytest.fixture
async def env(factory, tmp_path):
    world = await build_world(factory, tmp_path, [ScriptedTurn(text="ok")])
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
    issued = await SessionService(factory).issue(world.ctx.principal_id)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
        cookies={"codespy_dev": issued.token},
    ) as client:
        token = (await client.get("/api/v1/session")).json()["csrf_token"]
        yield world, app, Client(client, {"Origin": "http://testserver", "X-CSRF-Token": token})


@pytestmark_db
async def test_save_read_and_revisions(env):
    _world, _app, c = env
    first = (await c.get("settings")).json()
    assert first == {"kind": "settings", "content": "", "revision": 0}
    saved = await c.put("settings", '{ // mine\n "editor.fontSize": 15 }', 0)
    assert saved.status_code == 200 and saved.json()["revision"] == 1
    assert (await c.get("settings")).json()[
        "content"
    ] == '{ // mine\n "editor.fontSize": 15 }'  # text kept as written
    again = await c.put("settings", '{"editor.fontSize": 16}', 1)
    assert again.json()["revision"] == 2
    stale = await c.put("settings", '{"editor.fontSize": 99}', 1)
    assert (
        stale.status_code == 409
        and stale.json()["revision"] == 2
        and stale.json()["content"] == '{"editor.fontSize": 16}'
    )
    again_first = await c.put("settings", "{}", 0)  # a second "first save" is a conflict too
    assert again_first.status_code == 409
    # keybindings are separate
    assert (await c.get("keybindings")).json()["revision"] == 0
    assert (await c.put("keybindings", '[{"key":"f6","command":"x"}]', 0)).status_code == 200
    assert (await c.get("settings")).json()["revision"] == 2


@pytestmark_db
async def test_refused_content_and_csrf(env):
    _world, _app, c = env
    assert (await c.put("settings", '{"my.token": "x"}', 0)).status_code == 422
    assert (await c.put("settings", "[]", 0)).status_code == 422
    assert (await c.get("settings")).json()["revision"] == 0  # nothing stored
    no_csrf = await c.client.put(
        "/api/v1/me/settings",
        json={"content": "{}", "base_revision": 0},
        headers={"Origin": "http://testserver"},
    )
    assert no_csrf.status_code in {400, 403}
    too_big = await c.client.put(
        "/api/v1/me/settings",
        content=b"x" * 90_000,
        headers={**c.headers, "Content-Type": "application/json"},
    )
    assert too_big.status_code in {413, 422}


@pytestmark_db
async def test_each_person_has_their_own_and_a_stranger_sees_nothing(env, factory):
    world, app, c = env
    assert (await c.put("settings", '{"editor.fontSize": 18}', 0)).status_code == 200
    other = uuid4()
    await world.sql(
        "INSERT INTO principals (id, subject_key, display_name) VALUES (:p, :s, 'x')",
        p=other,
        s=f"o-{other}",
    )
    issued = await SessionService(factory).issue(other)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
        cookies={"codespy_dev": issued.token},
    ) as theirs:
        token = (await theirs.get("/api/v1/session")).json()["csrf_token"]
        assert (await theirs.get("/api/v1/me/settings")).json() == {
            "kind": "settings",
            "content": "",
            "revision": 0,
        }
        saved = await theirs.put(
            "/api/v1/me/settings",
            json={"content": '{"editor.fontSize": 9}', "base_revision": 0},
            headers={"Origin": "http://testserver", "X-CSRF-Token": token},
        )
        assert saved.status_code == 200 and saved.json()["revision"] == 1
    assert (await c.get("settings")).json()["content"] == '{"editor.fontSize": 18}'
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as anonymous:
        assert (await anonymous.get("/api/v1/me/settings")).status_code == 401
