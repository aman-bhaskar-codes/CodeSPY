# ruff: noqa: E501, S603, S607
"""The interactive shell in a real container: typing, resizing, Ctrl+C, limits, containment, cleanup.

Opt in with CODESPY_SANDBOX_IMAGE.
"""

import asyncio
import subprocess
import time
from uuid import uuid4

import pytest
from app.contracts.workspace import SandboxSpecV1, SnapshotRefV1, TerminalSpecV1

from tests.agent.sandbox.docker_support import IMAGE, Harness, requires_docker

pytestmark = [pytest.mark.sandbox, requires_docker]

SNAPSHOT = uuid4()
FILES = {"src/app.py": b"print('hi')\n", "README.md": b"# demo\n"}


async def until(terminal, text: bytes, *, seconds: float = 20) -> bytes:
    """Read output until it contains ``text``."""
    seen = bytearray()
    deadline = time.monotonic() + seconds
    while text not in seen:
        remaining = deadline - time.monotonic()
        assert remaining > 0, f"timed out waiting for {text!r}; saw {bytes(seen)!r}"
        chunk = await asyncio.wait_for(terminal.read(), remaining)
        assert chunk, f"the shell ended before {text!r}; saw {bytes(seen)!r}"
        seen.extend(chunk)
    return bytes(seen)


@pytest.fixture
async def box():
    harness = Harness({SNAPSHOT: FILES})
    org, repo, session = uuid4(), uuid4(), uuid4()
    handle = await harness.sandbox.acquire(
        SandboxSpecV1(org_id=org, session_id=session, image=IMAGE)
    )
    await harness.sandbox.materialize(
        handle, SnapshotRefV1(org_id=org, repository_id=repo, snapshot_id=SNAPSHOT)
    )
    yield harness, handle
    await harness.close()


def containers(harness: Harness) -> list[str]:
    result = subprocess.run(
        ["docker", "ps", "-aq", "--filter", f"label=codespy.sandbox.marker={harness.marker}"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    return result.stdout.split()


async def test_typing_runs_in_the_workspace_and_exit_codes_come_back(box):
    harness, handle = box
    terminal = await harness.sandbox.open_terminal(handle, TerminalSpecV1())
    try:
        await until(terminal, b"$ ")
        await terminal.write(b"cat README.md && echo done-$((6*7))\n")
        out = await until(terminal, b"done-42")
        assert b"# demo" in out
        await terminal.write(b"exit 3\n")
        while await terminal.read():
            pass
        await asyncio.sleep(0.2)
        assert terminal.exit_code == 3
    finally:
        await terminal.close()
    assert containers(harness) == []  # nothing left behind


async def test_the_window_size_reaches_the_shell_and_follows_a_resize(box):
    harness, handle = box
    terminal = await harness.sandbox.open_terminal(handle, TerminalSpecV1(cols=100, rows=30))
    try:
        await until(terminal, b"$ ")
        await terminal.write(b"stty size\n")
        await until(terminal, b"30 100")
        await terminal.resize(60, 20)
        # The resize reaches the container through the Docker client, which takes a moment.
        seen = b""
        for _ in range(30):
            await terminal.write(b"stty size; echo m$((6*7))\n")
            seen += await until(terminal, b"m42", seconds=10)
            if b"20 60" in seen:
                break
            await asyncio.sleep(0.3)
        assert b"20 60" in seen
    finally:
        await terminal.close()


async def test_ctrl_c_stops_a_running_command_and_the_shell_carries_on(box):
    harness, handle = box
    terminal = await harness.sandbox.open_terminal(handle, TerminalSpecV1())
    try:
        await until(terminal, b"$ ")
        await terminal.write(b"sleep 300\n")
        await asyncio.sleep(0.5)
        await terminal.write(b"\x03")
        await terminal.write(b"echo alive-again\n")
        await until(terminal, b"alive-again")
    finally:
        await terminal.close()


async def test_changes_made_in_the_shell_are_recorded_when_it_closes(box):
    harness, handle = box
    before = (await harness.sandbox.status(handle)).revision
    terminal = await harness.sandbox.open_terminal(handle, TerminalSpecV1())
    await until(terminal, b"$ ")
    await terminal.write(b"echo typed > made.txt\n")
    await asyncio.sleep(0.5)
    await terminal.close()
    assert (await harness.sandbox.read_file(handle, "made.txt")).content == "typed\n"
    assert (await harness.sandbox.status(handle)).revision == before + 1


async def test_the_shell_has_no_network_and_a_read_only_root(box):
    harness, handle = box
    terminal = await harness.sandbox.open_terminal(handle, TerminalSpecV1())
    try:
        await until(terminal, b"$ ")
        await terminal.write(
            b"(echo > /dev/tcp/1.1.1.1/53) 2>&1 | head -1; touch /usr/x 2>&1 | head -1; id -u\n"
        )
        out = await until(terminal, b"\n", seconds=20)
        out += await until(terminal, b"$ ", seconds=20)
        assert b"Read-only file system" in out or b"Permission denied" in out
        assert b"connected" not in out.lower()
    finally:
        await terminal.close()


async def test_a_shell_that_outlives_its_lifetime_is_ended_and_removed(box):
    harness, handle = box
    short = TerminalSpecV1.model_construct(cols=80, rows=24, cwd=".", lifetime_s=1, idle_s=900)
    terminal = await harness.sandbox.open_terminal(handle, short)
    await until(terminal, b"$ ")
    deadline = time.monotonic() + 15
    while await asyncio.wait_for(terminal.read(), max(deadline - time.monotonic(), 0.1)):
        pass
    assert terminal.ended_by == "lifetime" and terminal.exit_code is None
    await terminal.close()
    assert containers(harness) == []


async def test_releasing_the_sandbox_ends_its_shells(box):
    harness, handle = box
    terminal = await harness.sandbox.open_terminal(handle, TerminalSpecV1())
    await until(terminal, b"$ ")
    await harness.sandbox.release(handle)
    deadline = time.monotonic() + 15
    while await asyncio.wait_for(terminal.read(), max(deadline - time.monotonic(), 0.1)):
        pass
    await terminal.close()
    assert containers(harness) == []
