"""A person reading and saving workspace files over HTTP while the agent may be editing them."""

import asyncio
import hashlib
import os
from uuid import uuid4

import httpx
import pytest
from app.adapters.model.scripted import ScriptedTurn
from app.api.application import ApiSettings, ApplicationPorts, create_app
from app.contracts.workspace import FileChangeV1
from app.security.sessions import SessionService

from tests.agent.journey.support import APP_HASH, FILES, LOG, build_world

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head (revision 0054)",
)

MIB = 1024 * 1024


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


async def ready():
    return True


class Env:
    def __init__(self, world, client, headers):
        self.world, self.client, self.headers = world, client, headers
        self.url = f"/api/v1/agent-sessions/{world.session.id}/files"

    async def get(self, path):
        return await self.client.get(self.url, params={"path": path})

    async def put(self, path, content, base, headers=None):
        return await self.client.put(
            self.url,
            json={"path": path, "content": content, "base_hash": base},
            headers=self.headers if headers is None else headers,
        )

    async def workspace(self):
        world = self.world
        return await world.workspaces.open(
            world.ctx, world.session.id, world.session.repository_id, world.session.snapshot_id
        )

    async def agent_edit(self, path, content: bytes, base):
        ws = await self.workspace()
        return await self.world.workspaces.apply(
            ws,
            [FileChangeV1(op="write", path=path, content=content, expected_hash=base)],
            author="agent",
        )

    async def conflicts(self):
        return [e for e in await self.world.events() if e.type == "workspace.conflict"]

    async def revisions(self):
        return [e for e in await self.world.events() if e.type == "workspace.revision"]


@pytest.fixture
async def env(factory, tmp_path):
    world = await build_world(factory, tmp_path, [ScriptedTurn(text="ok")])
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
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
        cookies={"codespy_dev": issued.token},
    ) as client:
        token = (await client.get("/api/v1/session")).json()["csrf_token"]
        yield Env(world, client, {"Origin": "http://testserver", "X-CSRF-Token": token})


async def test_read_returns_exact_text_hash_and_revision(env):
    got = await env.get("src/app.py")
    assert got.status_code == 200
    assert got.json() == {
        "path": "src/app.py",
        "content": FILES["src/app.py"].decode(),
        "sha256": APP_HASH,
        "size": len(FILES["src/app.py"]),
        "revision": 0,
    }


async def test_read_errors(env):
    ws = await env.workspace()
    sandbox = env.world.sandbox
    await sandbox.write_files(
        ws.handle,
        (
            FileChangeV1(op="write", path="bin.dat", content=b"\xff\xfe\x00"),
            FileChangeV1(op="write", path="nul.txt", content=b"a\x00b"),
            FileChangeV1(op="write", path="big.txt", content=b"a" * (MIB + 1)),
            FileChangeV1(op="write", path=".env", content=b"SECRET=1\n"),
        ),
    )
    cases = {
        "nope.py": (404, "file_not_found"),
        "src": (None, None),  # a directory: never a 200
        "../etc/passwd": (422, "path_rejected"),
        "/abs": (422, "path_rejected"),
        ".env": (403, "sensitive_path"),
        "big.txt": (413, "file_too_large"),
        "bin.dat": (415, "not_text"),
        "nul.txt": (415, "not_text"),
    }
    for path, (status, code) in cases.items():
        got = await env.get(path)
        if status is None:
            assert got.status_code in {404, 415, 422}
        else:
            assert (got.status_code, got.json()["code"]) == (status, code), path


async def test_only_the_owner_reaches_files(env, factory):
    outsider = uuid4()
    await env.world.sql(
        "INSERT INTO principals (id, subject_key, display_name) VALUES (:p, :s, 'x')",
        p=outsider,
        s=f"outsider-{outsider}",
    )
    await env.world.sql(
        "INSERT INTO memberships (org_id, principal_id, role) VALUES (:o, :p, 'admin')",
        o=env.world.ctx.org_id,
        p=outsider,
    )
    issued = await SessionService(factory).issue(outsider)
    other = httpx.AsyncClient(
        transport=env.client._transport,
        base_url="http://testserver",
        cookies={"codespy_dev": issued.token},
    )
    async with other:
        token = (await other.get("/api/v1/session")).json()["csrf_token"]
        headers = {"Origin": "http://testserver", "X-CSRF-Token": token}
        assert (await other.get(env.url, params={"path": "src/app.py"})).status_code == 404
        put = await other.put(
            env.url,
            json={"path": "src/app.py", "content": "x", "base_hash": APP_HASH},
            headers=headers,
        )
        assert put.status_code == 404
    assert (await env.get("src/app.py")).json()["sha256"] == APP_HASH


async def test_write_records_one_user_revision(env):
    new = "def main():\n    return 7\n"
    put = await env.put("src/app.py", new, APP_HASH)
    assert put.status_code == 200
    assert put.json() == {"path": "src/app.py", "sha256": sha(new.encode()), "revision": 1}
    got = (await env.get("src/app.py")).json()
    assert got["content"] == new and got["revision"] == 1
    revisions = await env.revisions()
    assert [e.payload["author"] for e in revisions] == ["user"]
    assert revisions[0].payload["changed_paths"] == ["src/app.py"]


async def test_create_with_null_base_hash_and_existing_file_conflicts(env):
    created = await env.put("docs/new.md", "hello\n", None)
    assert created.status_code == 200
    assert created.json()["sha256"] == sha(b"hello\n")
    again = await env.put("docs/new.md", "other\n", None)
    assert again.status_code == 409
    body = again.json()
    assert body["code"] == "workspace_conflict"
    assert body["expected_hash"] is None and body["actual_hash"] == sha(b"hello\n")
    assert len(await env.conflicts()) == 1


async def test_stale_base_conflicts_once_and_never_overwrites(env):
    await env.agent_edit("src/app.py", b"agent version\n", APP_HASH)
    for _ in range(2):
        put = await env.put("src/app.py", "user version\n", APP_HASH)
        assert put.status_code == 409
        assert put.json() == {
            **put.json(),
            "code": "workspace_conflict",
            "path": "src/app.py",
            "expected_hash": APP_HASH,
            "actual_hash": sha(b"agent version\n"),
            "author_of_actual": "agent",
        }
    assert (await env.get("src/app.py")).json()["content"] == "agent version\n"
    conflicts = await env.conflicts()
    assert len(conflicts) == 1  # the repeat did not duplicate it
    assert conflicts[0].payload["author_of_actual"] == "agent"
    assert conflicts[0].payload["expected_hash"] == APP_HASH


async def test_conflict_author_is_user_when_the_user_changed_the_file(env):
    saved = (await env.put("src/app.py", "mine\n", APP_HASH)).json()
    assert saved["revision"] == 1
    stale = await env.put("src/app.py", "again\n", APP_HASH)
    assert stale.status_code == 409 and stale.json()["author_of_actual"] == "user"
    # the agent then changes it: the newest revision touching the path decides
    await env.agent_edit("src/app.py", b"agent\n", saved["sha256"])
    stale = await env.put("src/app.py", "again\n", saved["sha256"])
    assert stale.status_code == 409 and stale.json()["author_of_actual"] == "agent"


async def test_untouched_file_with_a_wrong_base_is_attributed_to_the_user(env):
    wrong = "f" * 64
    put = await env.put("src/app.py", "x\n", wrong)
    assert put.status_code == 409
    assert put.json()["author_of_actual"] == "user" and put.json()["actual_hash"] == APP_HASH


async def test_saving_identical_content_is_a_no_op(env):
    same = FILES["src/app.py"].decode()
    put = await env.put("src/app.py", same, APP_HASH)
    assert put.status_code == 200
    assert put.json() == {"path": "src/app.py", "sha256": APP_HASH, "revision": 0}
    assert await env.revisions() == []
    first = (await env.put("src/app.py", "v2\n", APP_HASH)).json()
    again = await env.put("src/app.py", "v2\n", first["sha256"])
    assert again.json() == first and len(await env.revisions()) == 1
    rows = await env.world.sql("SELECT count(*) AS n FROM workspace_revisions")
    assert rows[0]["n"] == 1


async def test_simultaneous_agent_and_user_edit_has_one_winner(env):
    for round_ in range(5):
        path = f"race{round_}.txt"
        base = (await env.put(path, "base\n", None)).json()["sha256"]
        agent, user = await asyncio.gather(
            env.agent_edit(path, b"agent\n", base),
            env.put(path, "user\n", base),
            return_exceptions=True,
        )
        agent_won = not isinstance(agent, BaseException)
        user_won = user.status_code == 200
        assert agent_won != user_won, (agent, user.status_code)
        final = (await env.get(path)).json()["content"]
        assert final == ("agent\n" if agent_won else "user\n")
        if not user_won:
            assert user.status_code == 409 and user.json()["author_of_actual"] == "agent"
        else:
            assert type(agent).__name__ == "WorkspaceConflict"
    assert all(c.payload["author_of_actual"] in {"agent", "user"} for c in await env.conflicts())


async def test_csrf_is_required_on_put(env):
    refused = await env.put("src/app.py", "x\n", APP_HASH, headers={})
    assert refused.status_code == 403
    assert (await env.get("src/app.py")).json()["sha256"] == APP_HASH


async def test_sensitive_paths_are_refused_on_put(env):
    for path in (".env", "config/id_rsa", "secrets/.env.production"):
        put = await env.put(path, "KEY=1\n", None)
        assert (put.status_code, put.json()["code"]) == (403, "sensitive_path"), path


async def test_content_cap_nul_and_bad_paths(env):
    big = await env.put("big.txt", "a" * (MIB + 1), None)
    assert (big.status_code, big.json()["code"]) == (413, "file_too_large")
    exact = await env.put("exact.txt", "a" * MIB, None)
    assert exact.status_code == 200
    multibyte = await env.put("wide.txt", "é" * (MIB // 2 + 1), None)  # 2 bytes each
    assert multibyte.status_code == 413
    nul = await env.put("nul.txt", "a\x00b", None)
    assert (nul.status_code, nul.json()["code"]) == (422, "not_text")
    bad = await env.put("../x", "a", None)
    assert (bad.status_code, bad.json()["code"]) == (422, "path_rejected")
    directory = await env.put("src", "a", None)
    assert directory.status_code in {409, 422}


async def test_busy_while_a_restore_holds_the_lease_but_not_while_the_agent_runs(env):
    world = env.world
    await world.control.acquire(world.ctx.org_id, world.session.id)  # a command between turns
    busy = await env.put("src/app.py", "x\n", APP_HASH)
    assert (busy.status_code, busy.json()["code"]) == (409, "restore_in_progress")
    await world.control.release(world.ctx.org_id, world.session.id)

    await world.control.acquire(world.ctx.org_id, world.session.id)  # the loop is running
    await world.control.set_status(world.ctx.org_id, world.session.id, "running", turn=1)
    ok = await env.put("src/app.py", "x\n", APP_HASH)
    assert ok.status_code == 200
    await world.control.release(world.ctx.org_id, world.session.id)
