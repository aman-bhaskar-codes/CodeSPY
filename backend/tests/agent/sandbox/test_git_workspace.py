# ruff: noqa: E501, S603, S607, RUF059
"""The session workspace as a real Git working tree (GH-1), on real containers, from a fixture repository made on this machine.
Opt in with CODESPY_SANDBOX_IMAGE set to the universal dev image (the slim image has no git)."""

import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import pytest
from app.adapters.sandbox.devcontainer import DevContainerSandbox
from app.adapters.sandbox.fake import MappingSnapshots
from app.contracts.workspace import ExecRequestV1, SandboxSpecV1, SnapshotRefV1
from app.ports.git_source import GitSource
from app.ports.sandbox import SandboxStateError

from tests.agent.sandbox.docker_support import IMAGE, Harness, requires_docker

pytestmark = [pytest.mark.sandbox, requires_docker]


def git(cwd: Path, *args: str) -> str:
    env = {
        "GIT_AUTHOR_NAME": "Dev",
        "GIT_AUTHOR_EMAIL": "dev@example.test",
        "GIT_COMMITTER_NAME": "Dev",
        "GIT_COMMITTER_EMAIL": "dev@example.test",
        "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
        "HOME": str(cwd),
    }
    return subprocess.run(
        ["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True
    ).stdout.strip()


@dataclass
class Fixture:
    path: Path
    head: str
    files: dict[str, bytes]


def make_repository(extra_in_commit: dict[str, bytes] | None = None) -> Fixture:
    root = Path(tempfile.mkdtemp(prefix="gitfix"))
    git(root, "init", "-q", "-b", "main")
    (root / "src").mkdir()
    (root / "src" / "app.py").write_text("def main():\n    return 1\n")
    (root / "README.md").write_text("# fixture\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "first")
    git(root, "switch", "-q", "-c", "feature")
    (root / "src" / "app.py").write_text("def main():\n    return 2\n")
    git(root, "commit", "-q", "-am", "second on feature")
    git(root, "switch", "-q", "main")
    (root / "docs.md").write_text("docs\n")
    for name, data in (extra_in_commit or {}).items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "third")
    head = git(root, "rev-parse", "HEAD")
    files = {p: (root / p).read_bytes() for p in git(root, "ls-files").splitlines()}
    return Fixture(root, head, files)


class Sources:
    def __init__(self, source: GitSource | None):
        self.source = source

    async def source_for(self, snapshot):
        return self.source


async def run(sandbox, handle, *argv):
    out = ""
    async for chunk in sandbox.exec(handle, ExecRequestV1(argv=argv, timeout_s=60)):
        if chunk.kind != "exit":
            out += chunk.text or ""
    return out.strip()


async def open_session(files, source, *, git_enabled=True):
    snapshot = uuid4()
    harness = Harness(
        {snapshot: files}, cls=DevContainerSandbox, git=git_enabled, git_sources=Sources(source)
    )
    spec = SandboxSpecV1(org_id=uuid4(), session_id=uuid4(), image=IMAGE)
    handle = await harness.sandbox.acquire(spec)
    ref = SnapshotRefV1(org_id=spec.org_id, repository_id=uuid4(), snapshot_id=snapshot)
    return harness, spec, handle, ref


async def test_a_clone_gives_real_history_on_a_branch_of_its_own_with_the_snapshot_files_unchanged():
    fx = make_repository()
    harness, spec, handle, ref = await open_session(
        fx.files, GitSource(fx.head, local_path=fx.path)
    )
    try:
        before = (await harness.sandbox.status(handle)).tree_hash
        revision = await harness.sandbox.materialize(handle, ref)
        branch = f"codespy/{spec.session_id.hex[:8]}"
        assert await run(harness.sandbox, handle, "git", "branch", "--show-current") == branch
        assert (
            await run(harness.sandbox, handle, "git", "rev-parse", "HEAD") == fx.head
        )  # the snapshot's commit
        log = (await run(harness.sandbox, handle, "git", "log", "--oneline", "main")).splitlines()
        assert len(log) == 2 and "first" in log[-1]  # the history came with it
        assert "feature" in await run(
            harness.sandbox, handle, "git", "branch", "-a"
        )  # and the other branches
        assert (
            await run(harness.sandbox, handle, "git", "status", "--porcelain") == ""
        )  # the working tree is exactly the commit
        assert await run(harness.sandbox, handle, "git", "config", "core.hooksPath") == "/dev/null"
        # .git is not part of the workspace the tools and the API see: the files and their digest are the snapshot's
        listed = await harness.sandbox.list_files(handle)
        assert sorted(f.path for f in listed.entries) == sorted(fx.files)
        assert revision.tree_hash == before or revision.file_count == len(fx.files)
        assert await run(harness.sandbox, handle, "ls", "-A", "/workspace") != ""
        assert ".codespy-clone-src" not in await run(
            harness.sandbox, handle, "ls", "-A", "/workspace"
        )
    finally:
        await harness.sandbox.release(handle)
        await harness.close()


async def test_a_second_materialize_changes_nothing_and_repository_hooks_never_run():
    fx = make_repository()
    harness, spec, handle, ref = await open_session(
        fx.files, GitSource(fx.head, local_path=fx.path)
    )
    try:
        await harness.sandbox.materialize(handle, ref)
        head = await run(harness.sandbox, handle, "git", "rev-parse", "HEAD")
        await harness.sandbox.materialize(handle, ref)  # opening the workspace again is a no-op
        assert await run(harness.sandbox, handle, "git", "rev-parse", "HEAD") == head
        # a hook the repository (or a person) puts in place does not run: hooks are off
        await run(
            harness.sandbox,
            handle,
            "sh",
            "-c",
            "printf '#!/bin/sh\\nexit 1\\n' > .git/hooks/pre-commit && chmod +x .git/hooks/pre-commit && echo change >> README.md",
        )
        out = await run(
            harness.sandbox,
            handle,
            "sh",
            "-c",
            "git -c user.name=t -c user.email=t@t commit -q -am x && echo committed",
        )
        assert out.endswith("committed")
    finally:
        await harness.sandbox.release(handle)
        await harness.close()


async def test_files_the_snapshot_left_out_are_restored_from_the_commit_so_the_repository_is_whole():
    fx = make_repository({"assets/logo.bin": b"\x00\x01binary"})
    admitted = {
        p: d for p, d in fx.files.items() if p != "assets/logo.bin"
    }  # admission skipped the binary
    harness, spec, handle, ref = await open_session(
        admitted, GitSource(fx.head, local_path=fx.path)
    )
    try:
        await harness.sandbox.materialize(handle, ref)
        assert await run(harness.sandbox, handle, "git", "status", "--porcelain") == ""
        assert (
            await run(
                harness.sandbox, handle, "sh", "-c", "test -f assets/logo.bin && echo present"
            )
            == "present"
        )
    finally:
        await harness.sandbox.release(handle)
        await harness.close()


async def test_a_snapshot_that_disagrees_with_its_commit_is_refused_and_leaves_no_workspace_behind():
    fx = make_repository()
    for broken in (
        {**fx.files, "src/app.py": b"def main():\n    return 999\n"},
        {**fx.files, "stray.txt": b"not in the commit\n"},
    ):
        harness, spec, handle, ref = await open_session(
            broken, GitSource(fx.head, local_path=fx.path)
        )
        try:
            with pytest.raises(SandboxStateError) as refused:
                await harness.sandbox.materialize(handle, ref)
            assert "differs from commit" in str(refused.value) and fx.head[:12] in str(
                refused.value
            )
            listed = await harness.sandbox.list_files(handle)
            assert list(listed.entries) == []  # nothing half-made is left to use
            assert (
                await run(
                    harness.sandbox, handle, "sh", "-c", "test -e .git && echo repo || echo none"
                )
                == "none"
            )
        finally:
            await harness.sandbox.release(handle)
            await harness.close()


async def test_an_upload_gets_a_new_repository_with_one_commit():
    files = {"main.py": b"print('hi')\n", "notes/todo.md": b"- ship\n"}
    harness, spec, handle, ref = await open_session(files, None)
    try:
        await harness.sandbox.materialize(handle, ref)
        assert (
            await run(harness.sandbox, handle, "git", "branch", "--show-current")
            == f"codespy/{spec.session_id.hex[:8]}"
        )
        log = await run(harness.sandbox, handle, "git", "log", "--format=%an|%s")
        assert log == "CodeSPY|Imported into CodeSPY"
        assert await run(harness.sandbox, handle, "git", "status", "--porcelain") == ""
        assert sorted((await run(harness.sandbox, handle, "git", "ls-files")).splitlines()) == [
            "main.py",
            "notes/todo.md",
        ]
    finally:
        await harness.sandbox.release(handle)
        await harness.close()


async def test_without_the_feature_there_is_no_repository_and_a_remote_source_needs_gh_2():
    files = {"a.txt": b"a\n"}
    harness, spec, handle, ref = await open_session(files, None, git_enabled=False)
    try:
        await harness.sandbox.materialize(handle, ref)
        assert (
            await run(harness.sandbox, handle, "sh", "-c", "test -e .git && echo repo || echo none")
            == "none"
        )
    finally:
        await harness.sandbox.release(handle)
        await harness.close()
    harness, spec, handle, ref = await open_session(
        files, GitSource("a" * 40, url="https://github.com/owner/repo.git")
    )
    try:
        with pytest.raises(SandboxStateError) as refused:
            await harness.sandbox.materialize(handle, ref)
        assert "GH-2" in str(refused.value)
    finally:
        await harness.sandbox.release(handle)
        await harness.close()


_ = MappingSnapshots


async def test_a_new_session_repository_has_a_default_identity_so_the_first_commit_works():
    fx = make_repository()
    harness, spec, handle, ref = await open_session(
        fx.files, GitSource(fx.head, local_path=fx.path)
    )
    try:
        await harness.sandbox.materialize(handle, ref)
        assert await run(harness.sandbox, handle, "git", "config", "user.name") == "CodeSPY"
        out = await run(
            harness.sandbox,
            handle,
            "sh",
            "-c",
            "echo change >> README.md && git commit -q -am x && echo committed",
        )
        assert out.endswith("committed")
    finally:
        await harness.sandbox.release(handle)
        await harness.close()


async def test_a_commit_is_by_the_signed_in_person_and_the_import_is_by_the_system():
    fx = make_repository()
    snapshot = uuid4()
    harness = Harness(
        {snapshot: fx.files},
        cls=DevContainerSandbox,
        git=True,
        git_sources=Sources(GitSource(fx.head, local_path=fx.path)),
    )
    spec = SandboxSpecV1(
        org_id=uuid4(),
        session_id=uuid4(),
        image=IMAGE,
        git_author_name="octo-cat",
        git_author_email="4242+octo-cat@users.noreply.github.com",
    )
    handle = await harness.sandbox.acquire(spec)
    ref = SnapshotRefV1(org_id=spec.org_id, repository_id=uuid4(), snapshot_id=snapshot)
    try:
        await harness.sandbox.materialize(handle, ref)
        await run(
            harness.sandbox, handle, "sh", "-c", "echo change >> README.md && git commit -q -am x"
        )
        who = await run(
            harness.sandbox, handle, "git", "log", "-1", "--format=%an <%ae> | %cn <%ce>"
        )
        assert (
            who
            == "octo-cat <4242+octo-cat@users.noreply.github.com> | octo-cat <4242+octo-cat@users.noreply.github.com>"
        )
    finally:
        await harness.sandbox.release(handle)
        await harness.close()
