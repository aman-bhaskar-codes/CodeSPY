# ruff: noqa: E501, S603, S607, ASYNC240
"""A person's home between sessions (DE-6): the store without Docker, and dev containers that mount it (opt in with CODESPY_SANDBOX_IMAGE)."""

import io
import os
import tempfile
import time
import zipfile
from pathlib import Path
from uuid import uuid4

import pytest
from app.adapters.sandbox.devcontainer import DevContainerSandbox
from app.adapters.sandbox.homes import HomeStore
from app.contracts.workspace import ExecRequestV1, SandboxSpecV1
from app.ports.sandbox import SandboxLimit

from tests.agent.sandbox.docker_support import IMAGE, Harness, requires_docker

MIB = 1024 * 1024


def write(path: Path, size: int, age_s: float = 0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    if age_s:
        t = time.time() - age_s
        os.utime(path, (t, t))


# -- the store -----------------------------------------------------------------------------------


def test_the_oldest_cache_files_go_first_and_a_persons_own_files_never_do(tmp_path):
    store = HomeStore(tmp_path, quota_bytes=3 * MIB)
    org, who = uuid4(), uuid4()
    home = store.ensure(org, who)
    write(home / ".npm" / "old", MIB, age_s=1000)
    write(home / ".npm" / "newer", MIB, age_s=10)
    write(home / ".cache" / "pip" / "wheel", MIB, age_s=500)
    write(home / "notes.txt", MIB)  # not a cache
    usage = store.enforce(org, who)
    assert usage.size <= 3 * MIB and not usage.over_quota and usage.evicted == MIB
    assert not (home / ".npm" / "old").exists()  # the oldest cache file went
    assert (home / ".npm" / "newer").exists() and (home / ".cache" / "pip" / "wheel").exists()
    assert (home / "notes.txt").exists()


def test_a_home_whose_own_files_exceed_the_quota_is_reported_over_and_nothing_of_theirs_is_deleted(
    tmp_path,
):
    store = HomeStore(tmp_path, quota_bytes=2 * MIB)
    org, who = uuid4(), uuid4()
    home = store.ensure(org, who)
    write(home / "big.bin", 3 * MIB)
    write(home / ".m2" / "repo" / "jar", MIB, age_s=100)
    usage = store.enforce(org, who)
    assert (
        usage.over_quota
        and (home / "big.bin").exists()
        and not (home / ".m2" / "repo" / "jar").exists()
    )
    store.reset(org, who)
    assert list(home.iterdir()) == [] and not store.enforce(org, who).over_quota


def test_homes_are_per_person_and_per_organisation(tmp_path):
    store = HomeStore(tmp_path)
    org, other_org, a, b = uuid4(), uuid4(), uuid4(), uuid4()
    paths = {store.ensure(org, a), store.ensure(org, b), store.ensure(other_org, a)}
    assert len(paths) == 3 and all(p.is_relative_to(store.root) for p in paths)


def test_symlinks_are_never_followed_evicted_through_or_archived(tmp_path):
    store = HomeStore(tmp_path, quota_bytes=MIB)
    org, who = uuid4(), uuid4()
    home = store.ensure(org, who)
    outside = Path(tempfile.mkdtemp(prefix="outside"))
    write(outside / "secret.txt", 2 * MIB)
    (home / ".npm").mkdir()
    (home / ".npm" / "link").symlink_to(outside)  # a cache folder that points elsewhere
    (home / "file-link").symlink_to(outside / "secret.txt")
    write(home / "ok.txt", 100)
    usage = store.enforce(org, who)
    assert (outside / "secret.txt").exists()  # nothing outside the home was touched
    assert usage.size == 100
    out = io.BytesIO()
    assert store.write_zip(org, who, out) == 1
    assert zipfile.ZipFile(io.BytesIO(out.getvalue())).namelist() == ["ok.txt"]


# -- dev containers ---------------------------------------------------------------------------------

docker = pytest.mark.sandbox, requires_docker


async def run(sandbox, handle, *argv):
    out, last = "", None
    async for chunk in sandbox.exec(handle, ExecRequestV1(argv=argv, timeout_s=30)):
        if chunk.kind == "exit":
            last = chunk
        else:
            out += chunk.text or ""
    return out, last


def sandbox_with(homes):
    harness = Harness({}, cls=DevContainerSandbox, homes=homes)
    return harness


@pytest.mark.sandbox
@requires_docker
async def test_a_file_in_the_home_is_there_in_the_next_session_of_the_same_person_only():
    root = Path(tempfile.mkdtemp(prefix="homes"))
    harness = sandbox_with(HomeStore(root))
    org, me, you = uuid4(), uuid4(), uuid4()
    try:
        first = await harness.sandbox.acquire(
            SandboxSpecV1(org_id=org, session_id=uuid4(), image=IMAGE, principal_id=me)
        )
        _, exit_chunk = await run(
            harness.sandbox,
            first,
            "sh",
            "-c",
            'echo remembered > "$HOME/.bashrc-test" && mkdir -p "$HOME/.npm/_cacache"',
        )
        assert exit_chunk.exit_code == 0
        await harness.sandbox.release(first)  # the session ends; the container goes

        second = await harness.sandbox.acquire(
            SandboxSpecV1(org_id=org, session_id=uuid4(), image=IMAGE, principal_id=me)
        )
        out, _ = await run(harness.sandbox, second, "sh", "-c", 'cat "$HOME/.bashrc-test"')
        assert out.strip() == "remembered"

        other_person = await harness.sandbox.acquire(
            SandboxSpecV1(org_id=org, session_id=uuid4(), image=IMAGE, principal_id=you)
        )
        out, _ = await run(harness.sandbox, other_person, "sh", "-c", 'ls -A "$HOME"; echo end')
        assert "bashrc-test" not in out
        other_org = await harness.sandbox.acquire(
            SandboxSpecV1(org_id=uuid4(), session_id=uuid4(), image=IMAGE, principal_id=me)
        )
        out, _ = await run(harness.sandbox, other_org, "sh", "-c", 'ls -A "$HOME"; echo end')
        assert "bashrc-test" not in out
    finally:
        await harness.close()


@pytest.mark.sandbox
@requires_docker
async def test_without_a_principal_the_home_is_still_a_bounded_tmpfs_that_goes_with_the_container():
    root = Path(tempfile.mkdtemp(prefix="homes"))
    harness = sandbox_with(HomeStore(root))
    try:
        handle = await harness.sandbox.acquire(
            SandboxSpecV1(org_id=uuid4(), session_id=uuid4(), image=IMAGE)
        )
        _, exit_chunk = await run(harness.sandbox, handle, "sh", "-c", 'echo x > "$HOME/f"')
        assert exit_chunk.exit_code == 0
        assert not any(root.iterdir())  # nothing persisted on the host
    finally:
        await harness.close()


@pytest.mark.sandbox
@requires_docker
async def test_over_quota_caches_are_evicted_and_a_home_that_stays_over_refuses_commands_until_reset():
    root = Path(tempfile.mkdtemp(prefix="homes"))
    store = HomeStore(root, quota_bytes=2 * MIB)
    harness = sandbox_with(store)
    org, me = uuid4(), uuid4()
    home = store.ensure(org, me)
    write(home / ".npm" / "old", 2 * MIB, age_s=500)
    write(home / "mine.bin", MIB)
    try:
        handle = await harness.sandbox.acquire(
            SandboxSpecV1(org_id=org, session_id=uuid4(), image=IMAGE, principal_id=me)
        )
        assert (
            not (home / ".npm" / "old").exists() and (home / "mine.bin").exists()
        )  # evicted when the session started
        _, exit_chunk = await run(harness.sandbox, handle, "sh", "-c", "true")
        assert exit_chunk.exit_code == 0

        write(home / "more.bin", 2 * MIB)  # the person's own files now exceed the quota
        harness.sandbox._home_checked.clear()  # let the periodic check run again
        with pytest.raises(SandboxLimit) as limit:
            await run(harness.sandbox, handle, "sh", "-c", "true")
        assert limit.value.args[0] == "home_over_quota"
        assert (home / "mine.bin").exists() and (
            home / "more.bin"
        ).exists()  # nothing of theirs was deleted

        store.reset(org, me)
        out, exit_chunk = await run(harness.sandbox, handle, "sh", "-c", "echo fine")
        assert out.strip() == "fine"
    finally:
        await harness.close()
