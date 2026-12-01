# ruff: noqa: E501
"""The workspace file system routes (VSC-2) over HTTP: every operation, conflicts, replay, isolation, hostile paths."""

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
    reason="requires the current schema head",
)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


async def ready():
    return True


class Env:
    def __init__(self, world, client, headers):
        self.world, self.client, self.headers = world, client, headers
        self.base = f"/api/v1/agent-sessions/{world.session.id}/fs"

    async def get(self, op, **params):
        return await self.client.get(f"{self.base}/{op}", params=params)

    async def put(self, path, data: bytes, headers=None, **params):
        return await self.client.put(
            f"{self.base}/file",
            params={"path": path, **params},
            content=data,
            headers={**self.headers, **(headers or {})},
        )

    async def post(self, op, body, headers=None):
        return await self.client.post(
            f"{self.base}/{op}", json=body, headers=headers or self.headers
        )

    async def names(self, path="."):
        return {e["name"]: e["type"] for e in (await self.get("dir", path=path)).json()["entries"]}

    async def workspace(self):
        w = self.world
        return await w.workspaces.open(
            w.ctx, w.session.id, w.session.repository_id, w.session.snapshot_id
        )

    async def agent_edit(self, path, content: bytes, base):
        return await self.world.workspaces.apply(
            await self.workspace(),
            [FileChangeV1(op="write", path=path, content=content, expected_hash=base)],
            author="agent",
        )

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


async def test_stat_dir_and_read(env):
    root = (await env.get("stat", path=".")).json()
    assert root["type"] == "directory" and root["hash"] is None
    file = (await env.get("stat", path="src/app.py")).json()
    assert (
        file["type"] == "file"
        and file["size"] == len(FILES["src/app.py"])
        and file["hash"] == APP_HASH
    )
    assert (await env.get("stat", path="src")).json()["type"] == "directory"
    assert (await env.get("stat", path="nope")).status_code == 404

    assert await env.names() == {
        "src": "directory",
        "tests": "directory",
        "pyproject.toml": "file",
        "README.md": "file",
    }
    listed = (await env.get("dir", path="src")).json()
    assert listed == {
        "entries": [{"name": "app.py", "type": "file", "hash": APP_HASH}],
        "next_cursor": None,
    }
    assert (await env.get("dir", path="src/app.py")).status_code == 422
    assert (await env.get("dir", path="missing")).status_code == 404

    got = await env.get("file", path="src/app.py")
    assert got.status_code == 200 and got.content == FILES["src/app.py"]
    assert (
        got.headers["etag"] == f'"{APP_HASH}"'
        and got.headers["content-disposition"] == "attachment"
    )
    assert (await env.get("file", path="src")).status_code == 422


async def test_paging_is_by_name_with_a_cursor(env):
    ws = await env.workspace()
    await env.world.sandbox.write_files(
        ws.handle,
        tuple(
            FileChangeV1(op="write", path=f"many/f{i:04d}.txt", content=b"x") for i in range(150)
        ),
    )
    seen, cursor = [], None
    for _ in range(3):
        page = (await env.get("dir", path="many", **({"cursor": cursor} if cursor else {}))).json()
        seen += [e["name"] for e in page["entries"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert seen == [f"f{i:04d}.txt" for i in range(150)]


async def test_hostile_and_sensitive_paths(env):
    for path in ["../etc/passwd", "/abs", "a//b", "a/./b", ".git/config", "a\\b"]:
        assert (await env.get("stat", path=path)).status_code == 422, path
        assert (await env.put(path, b"x", create="true")).status_code == 422, path
    ws = await env.workspace()
    await env.world.sandbox.write_files(
        ws.handle, (FileChangeV1(op="write", path=".env", content=b"SECRET=1\n"),)
    )
    assert (await env.get("file", path=".env")).status_code == 403
    assert ".env" not in await env.names()  # a sensitive file is not listed
    assert (await env.post("rename", {"from": ".env", "to": "x.txt"})).status_code == 403


async def test_write_create_overwrite_and_if_match(env):
    created = await env.put("docs/new.md", b"hello\n", create="true")
    assert created.status_code == 200 and created.json()["hash"] == sha(b"hello\n")
    assert (await env.put("docs/new.md", b"again\n", create="true")).status_code == 409  # exists
    assert (await env.put("docs/missing.md", b"x")).status_code == 404  # not create
    over = await env.put("docs/new.md", b"v2\n", create="true", overwrite="true")
    assert over.status_code == 200
    ok = await env.put("docs/new.md", b"v3\n", headers={"If-Match": f'"{over.json()["hash"]}"'})
    assert ok.status_code == 200
    stale = await env.put("docs/new.md", b"v4\n", headers={"If-Match": f'"{over.json()["hash"]}"'})
    assert stale.status_code == 412 and stale.json()["code"] == "workspace_conflict"
    assert (await env.put("docs/new.md", b"v4\n", headers={"If-Match": "zz"})).status_code == 422
    assert (await env.get("file", path="docs/new.md")).content == b"v3\n"
    # a directory, and a path below a file
    assert (await env.put("src", b"x", create="true")).status_code == 409
    assert (await env.put("src/app.py/deeper", b"x", create="true")).status_code == 409
    # binary content is stored byte for byte
    blob = bytes(range(256))
    assert (await env.put("bin/blob.dat", blob, create="true")).status_code == 200
    assert (await env.get("file", path="bin/blob.dat")).content == blob


async def test_an_agent_edit_makes_the_users_save_conflict_and_the_save_replays_as_a_no_op(env):
    await env.agent_edit("src/app.py", b"agent version\n", APP_HASH)
    stale = await env.put("src/app.py", b"user\n", headers={"If-Match": f'"{APP_HASH}"'})
    assert stale.status_code == 412 and stale.json()["author_of_actual"] == "agent"
    first = await env.put("notes.txt", b"n\n", create="true")
    before = len(await env.revisions())
    second = await env.put("notes.txt", b"n\n", create="true", overwrite="true")
    assert second.status_code == 200 and second.json()["hash"] == first.json()["hash"]
    assert len(await env.revisions()) == before  # the same content again writes nothing


async def test_size_limits(env):
    big = b"a" * (8 * 1024 * 1024 + 1)
    assert (await env.put("big.bin", big, create="true")).status_code == 413
    assert (await env.get("stat", path="big.bin")).status_code == 404


async def test_mkdir_delete_rename_and_copy(env):
    assert (await env.post("mkdir", {"path": "empty/dir"})).status_code == 200
    assert (await env.get("stat", path="empty/dir")).json()["type"] == "directory"
    assert (await env.get("dir", path="empty/dir")).json()[
        "entries"
    ] == []  # the placeholder is hidden
    assert (await env.post("mkdir", {"path": "empty/dir"})).status_code == 409
    assert (await env.post("mkdir", {"path": "README.md/x"})).status_code == 409

    # a directory holding only the placeholder is empty, so a non-recursive delete takes it
    assert (await env.post("delete", {"path": "empty", "recursive": False})).status_code == 200
    assert (await env.get("stat", path="empty/dir")).status_code == 404
    assert (await env.post("delete", {"path": "src", "recursive": False})).status_code == 409
    assert (await env.post("delete", {"path": "nope", "recursive": True})).status_code == 404

    renamed = await env.post("rename", {"from": "src", "to": "lib"})
    assert renamed.status_code == 200
    assert (await env.get("file", path="lib/app.py")).content == FILES["src/app.py"]
    assert (await env.get("stat", path="src")).status_code == 404
    assert (await env.post("rename", {"from": "lib", "to": "lib/inner"})).status_code == 422
    assert (await env.post("rename", {"from": "lib/app.py", "to": "README.md"})).status_code == 409
    assert (
        await env.post("rename", {"from": "lib/app.py", "to": "README.md", "overwrite": True})
    ).status_code == 200
    assert (await env.get("file", path="README.md")).content == FILES["src/app.py"]

    copied = await env.post("copy", {"from": "tests", "to": "tests_copy"})
    assert copied.status_code == 200
    assert (await env.get("file", path="tests_copy/test_app.py")).content == FILES[
        "tests/test_app.py"
    ]
    assert (await env.get("file", path="tests/test_app.py")).content == FILES["tests/test_app.py"]
    assert (await env.post("copy", {"from": "tests", "to": "tests_copy"})).status_code == 409
    assert (
        await env.post("copy", {"from": "tests", "to": "tests_copy", "overwrite": True})
    ).status_code == 200
    # every write is one user revision
    assert {e.payload["author"] for e in await env.revisions()} == {"user"}


async def test_a_directory_with_more_than_200_files_is_renamed_in_several_calls(env):
    ws = await env.workspace()
    for start in range(0, 450, 150):
        await env.world.sandbox.write_files(
            ws.handle,
            tuple(
                FileChangeV1(op="write", path=f"bulk/f{i:04d}.txt", content=b"%d" % i)
                for i in range(start, start + 150)
            ),
        )
    assert (await env.post("rename", {"from": "bulk", "to": "moved"})).status_code == 200
    assert len((await env.get("dir", path="moved")).json()["entries"]) == 450
    assert (await env.get("stat", path="bulk")).status_code == 404


async def test_writes_need_the_csrf_token_and_other_users_see_nothing(env, factory):
    assert (
        await env.client.put(
            f"{env.base}/file",
            params={"path": "x.txt", "create": "true"},
            content=b"x",
            headers={"Origin": "http://testserver"},
        )
    ).status_code in {403, 400}
    assert (
        await env.post("mkdir", {"path": "x"}, headers={"Origin": "http://testserver"})
    ).status_code in {403, 400}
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
    async with httpx.AsyncClient(
        transport=env.client._transport,
        base_url="http://testserver",
        cookies={"codespy_dev": issued.token},
    ) as other:
        token = (await other.get("/api/v1/session")).json()["csrf_token"]
        headers = {"Origin": "http://testserver", "X-CSRF-Token": token}
        for op, params in [
            ("stat", {"path": "."}),
            ("dir", {"path": "."}),
            ("file", {"path": "README.md"}),
        ]:
            assert (await other.get(f"{env.base}/{op}", params=params)).status_code == 404, op
        assert (
            await other.put(
                f"{env.base}/file",
                params={"path": "x.txt", "create": "true"},
                content=b"x",
                headers=headers,
            )
        ).status_code == 404
        for op, body in [
            ("mkdir", {"path": "x"}),
            ("delete", {"path": "README.md", "recursive": False}),
            ("rename", {"from": "README.md", "to": "y"}),
            ("copy", {"from": "README.md", "to": "y"}),
        ]:
            assert (
                await other.post(f"{env.base}/{op}", json=body, headers=headers)
            ).status_code == 404, op
    assert (await env.get("file", path="README.md")).content == FILES["README.md"]


async def test_search_runs_grep_in_the_sandbox_filters_and_truncates(env):
    from app.adapters.sandbox.fake import ScriptedExec

    out = "".join(
        f"./{p}\x00{n}:{t}\n"
        for p, n, t in [
            ("src/app.py", 2, "    return 1"),
            ("tests/test_app.py", 2, "    assert main() == 2"),
            (".env", 1, "SECRET=return"),
            ("src/app.py", 9, "x" * 600),
            ("docs/readme.md", 3, "return later"),
        ]
    )
    env.world.sandbox.script(("grep",), ScriptedExec(stdout=out))
    base = {"q": "return"}

    everything = (await env.get("search", **base)).json()
    assert [(m["path"], m["line"]) for m in everything["matches"]] == [
        ("src/app.py", 2),
        ("tests/test_app.py", 2),
        ("src/app.py", 9),
        ("docs/readme.md", 3),
    ]  # the credential file is never listed
    assert len(everything["matches"][2]["text"]) == 400 and everything["truncated"] is False

    only_py = await env.client.get(
        f"{env.base}/search", params=[("q", "return"), ("include", "*.py")]
    )
    assert {m["path"] for m in only_py.json()["matches"]} == {"src/app.py", "tests/test_app.py"}
    not_tests = await env.client.get(
        f"{env.base}/search", params=[("q", "return"), ("exclude", "tests"), ("exclude", "*.md")]
    )
    assert {m["path"] for m in not_tests.json()["matches"]} == {"src/app.py"}
    capped = (await env.get("search", q="return", limit="2")).json()
    assert len(capped["matches"]) == 2 and capped["truncated"] is True

    sent = env.world.sandbox.exec_calls[-1].argv
    assert (
        sent[:4] == ("grep", "-rnIHZ", "--exclude-dir=.git", "-F")
        and "-i" in sent
        and "-w" not in sent
    )
    await env.get("search", q="a.b", regex="true", case="true", word="true")
    sent = env.world.sandbox.exec_calls[-1].argv
    assert "-E" in sent and "-i" not in sent and "-w" in sent and sent[-3:] == ("a.b", "--", ".")


async def test_search_refuses_bad_patterns_times_out_and_is_scoped(env, factory):
    from app.adapters.sandbox.fake import ScriptedExec

    assert (await env.get("search", q="")).status_code == 422
    assert (await env.get("search", q="x" * 513)).status_code == 422
    env.world.sandbox.script(
        ("grep",), ScriptedExec(stderr="grep: Unmatched ( or \\(\n", exit_code=2)
    )
    bad = await env.get("search", q="(", regex="true")
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_pattern"
    env.world.sandbox.script(("grep",), ScriptedExec(exit_code=1))
    assert (await env.get("search", q="nothing")).json() == {"matches": [], "truncated": False}
    env.world.sandbox.script(("grep",), ScriptedExec(delay_s=60.0))
    assert (await env.get("search", q="slow")).status_code == 504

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
    async with httpx.AsyncClient(
        transport=env.client._transport,
        base_url="http://testserver",
        cookies={"codespy_dev": issued.token},
    ) as other:
        assert (await other.get(f"{env.base}/search", params={"q": "return"})).status_code == 404


async def test_paths_lists_every_file_without_placeholders_or_credentials(env):
    assert (await env.post("mkdir", {"path": "empty/dir"})).status_code == 200
    ws = await env.workspace()
    await env.world.sandbox.write_files(
        ws.handle, (FileChangeV1(op="write", path=".env", content=b"SECRET=1\n"),)
    )
    listed = (await env.get("files")).json()
    assert listed == {
        "paths": ["README.md", "pyproject.toml", "src/app.py", "tests/test_app.py"],
        "truncated": False,
    }


class FakeBase:
    """The snapshot the session started from: the demo files as the workspace first held them."""

    async def hashes(self):
        return {p: sha(d) for p, d in FILES.items()}

    async def read(self, path):
        return FILES.get(path)


async def test_changes_and_base_files_against_the_starting_snapshot(env):
    assert (await env.get("changes")).status_code == 404  # no base snapshot configured
    deps = env.world.commands.runner.d

    async def base_files(_row):
        return FakeBase()

    deps.base_files = base_files
    assert (await env.get("changes")).json() == {"changes": [], "truncated": False}
    assert (
        await env.put("src/app.py", b"changed\n", headers={"If-Match": f'"{APP_HASH}"'})
    ).status_code == 200
    assert (await env.put("docs/new.md", b"new\n", create="true")).status_code == 200
    assert (await env.post("delete", {"path": "README.md", "recursive": False})).status_code == 200
    assert (
        await env.post("mkdir", {"path": "empty"})
    ).status_code == 200  # a placeholder is not a change
    ws = await env.workspace()
    await env.world.sandbox.write_files(
        ws.handle, (FileChangeV1(op="write", path=".env", content=b"S=1\n"),)
    )
    got = (await env.get("changes")).json()
    assert got == {
        "changes": [
            {"path": "README.md", "status": "D"},
            {"path": "docs/new.md", "status": "A"},
            {"path": "src/app.py", "status": "M"},
        ],
        "truncated": False,
    }
    original = await env.get("base", path="src/app.py")
    assert original.status_code == 200 and original.content == FILES["src/app.py"]
    assert original.headers["etag"] == f'"{APP_HASH}"'
    assert (await env.get("base", path="docs/new.md")).status_code == 404  # it did not exist then
    assert (await env.get("base", path="README.md")).content == FILES[
        "README.md"
    ]  # deleted since, still readable
    assert (await env.get("base", path="../x")).status_code == 422
