# ruff: noqa: S603, S607, E501, ASYNC221
"""The dev-container sandbox against real containers: the shared contract, and what makes it different.
Opt in with CODESPY_SANDBOX_IMAGE."""

import asyncio
import subprocess
from uuid import uuid4

import pytest
from app.adapters.sandbox.devcontainer import DevContainerSandbox
from app.contracts.workspace import ExecRequestV1, SandboxSpecV1

from tests.agent.sandbox.contract import SandboxContract
from tests.agent.sandbox.docker_support import IMAGE, Harness, requires_docker

pytestmark = [pytest.mark.sandbox, requires_docker]


class TestDevContainerContract(SandboxContract):
    image_name = IMAGE

    @pytest.fixture(autouse=True)
    async def _cleanup(self):
        self.harnesses = []
        yield
        for harness in self.harnesses:
            await harness.close()

    async def build(self, snapshots):
        harness = Harness(snapshots, cls=DevContainerSandbox)
        self.harnesses.append(harness)
        return harness.sandbox

    def cmd(self, sandbox, *, stdout="", stderr="", exit_code=0, delay_s=0.0, stdout_bytes=0):
        steps = []
        if stdout_bytes:
            steps.append(f"head -c {stdout_bytes} /dev/zero | tr '\\0' x")
        if stdout:
            steps.append('printf %s "$0"')
        if stderr:
            steps.append('printf %s "$1" >&2')
        if delay_s:
            steps.append(f"sleep {delay_s}")
        steps.append(f"exit {exit_code}")
        return ("sh", "-c", ";".join(steps), stdout, stderr)


async def _run(sandbox, handle, *argv, timeout_s=20):
    out, exit_chunk = "", None
    async for chunk in sandbox.exec(handle, ExecRequestV1(argv=argv, timeout_s=timeout_s)):
        if chunk.kind == "exit":
            exit_chunk = chunk
        else:
            out += chunk.text or ""
    return out, exit_chunk


@pytest.fixture
async def dev():
    harness = Harness({}, cls=DevContainerSandbox)
    spec = SandboxSpecV1(org_id=uuid4(), session_id=uuid4(), image=IMAGE)
    handle = await harness.sandbox.acquire(spec)
    yield harness.sandbox, handle, spec
    await harness.close()


async def test_one_container_serves_every_command(dev):
    sandbox, handle, spec = dev
    first, _ = await _run(sandbox, handle, "sh", "-c", "cat /proc/self/cgroup | head -1; hostname")
    second, _ = await _run(sandbox, handle, "sh", "-c", "cat /proc/self/cgroup | head -1; hostname")
    assert first == second
    listed = subprocess.run(
        ["docker", "ps", "-q", "--filter", f"name=codespy-dev-{spec.session_id}"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert len(listed.stdout.split()) == 1


async def test_a_background_process_survives_its_command_and_is_listed(dev):
    sandbox, handle, _ = dev
    _, exit_chunk = await _run(sandbox, handle, "sh", "-c", "nohup sleep 300 >/dev/null 2>&1 &")
    assert exit_chunk.exit_code == 0
    await asyncio.sleep(0.5)
    rows = await sandbox.processes(handle)
    sleepers = [r for r in rows if r["argv"][:2] == ["sleep", "300"]]
    assert sleepers, rows
    # a later command sees it too
    out, _ = await _run(
        sandbox,
        handle,
        "sh",
        "-c",
        "for p in /proc/[0-9]*; do tr '\\0' ' ' < $p/cmdline; echo; done",
    )
    assert "sleep 300" in out
    assert await sandbox.kill_process(handle, sleepers[0]["pid"])
    await asyncio.sleep(0.3)
    assert not [r for r in await sandbox.processes(handle) if r["argv"][:2] == ["sleep", "300"]]


async def test_timeout_kills_the_command_and_its_children_but_not_the_container(dev):
    sandbox, handle, _ = dev
    _, _ = await _run(sandbox, handle, "sh", "-c", "nohup sleep 301 >/dev/null 2>&1 &")
    started = asyncio.get_event_loop().time()
    _, exit_chunk = await _run(
        sandbox, handle, "sh", "-c", "sleep 100 & sleep 100; echo not-reached", timeout_s=2
    )
    assert exit_chunk.timed_out
    assert asyncio.get_event_loop().time() - started < 15
    await asyncio.sleep(0.3)
    rows = await sandbox.processes(handle)
    assert not [r for r in rows if r["argv"][:2] == ["sleep", "100"]]
    assert [r for r in rows if r["argv"][:2] == ["sleep", "301"]]  # the person's own process stays
    out, _ = await _run(sandbox, handle, "echo", "still-up")
    assert out.strip() == "still-up"


async def test_the_container_keeps_the_isolation_flags(dev):
    sandbox, handle, spec = dev
    out, _ = await _run(
        sandbox, handle, "sh", "-c", "id -u; touch /etc/x 2>&1; cat /proc/net/dev | wc -l"
    )
    uid, *_ = out.split("\n")
    assert uid != "0"
    assert "Read-only file system" in out
    inspect = subprocess.run(
        [
            "docker",
            "inspect",
            f"codespy-dev-{spec.session_id}",
            "--format",
            "{{.HostConfig.NetworkMode}} {{.HostConfig.ReadonlyRootfs}} {{.HostConfig.PidsLimit}} {{.HostConfig.CapDrop}}",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    assert inspect[0] == "none" and inspect[1] == "true"
    assert int(inspect[2]) == spec.pids
    assert "ALL" in inspect[3]


async def test_a_fork_bomb_is_contained_by_the_pids_cap(dev):
    sandbox, handle, spec = dev
    _, exit_chunk = await _run(
        sandbox,
        handle,
        "sh",
        "-c",
        "i=0; while [ $i -lt 5000 ]; do sleep 30 & i=$((i+1)); done; wait",
        timeout_s=5,
    )
    assert exit_chunk is not None
    await asyncio.sleep(1)
    await _run(sandbox, handle, "echo", "alive")  # may need the leftovers killed first
    rows = await sandbox.processes(handle)
    assert len(rows) <= spec.pids
    for row in rows:
        if row["argv"][:1] == ["sleep"]:
            await sandbox.kill_process(handle, row["pid"])


async def test_release_removes_the_container(dev):
    sandbox, handle, spec = dev
    await sandbox.release(handle)
    listed = subprocess.run(
        ["docker", "ps", "-aq", "--filter", f"name=codespy-dev-{spec.session_id}"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert listed.stdout.strip() == ""


async def test_the_kill_switch_stops_the_organisations_containers_within_five_seconds(dev):
    import time

    sandbox, handle, spec = dev
    other = SandboxSpecV1(org_id=uuid4(), session_id=uuid4(), image=IMAGE)
    other_handle = await sandbox.acquire(
        other
    )  # another organisation's container must be left alone
    _, _ = await _run(sandbox, handle, "sh", "-c", "nohup sleep 305 >/dev/null 2>&1 &")
    began = time.monotonic()
    assert await sandbox.stop_org(spec.org_id) == 1
    assert time.monotonic() - began < 5

    def running(session):
        return subprocess.run(
            ["docker", "ps", "-q", "--filter", f"name=codespy-dev-{session}"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()

    assert running(spec.session_id) == []
    assert len(running(other.session_id)) == 1
    out, _ = await _run(sandbox, other_handle, "echo", "untouched")
    assert out.strip() == "untouched"
    # the stopped session starts a fresh container on its next acquire
    again = await sandbox.acquire(spec)
    out, _ = await _run(sandbox, again, "echo", "back")
    assert out.strip() == "back"


async def test_the_universal_dev_image_toolchains_run_in_the_dev_container(dev):
    """With CODESPY_SANDBOX_IMAGE=codespy-dev-universal:dev the toolchains run under the container's real flags (no network)."""
    sandbox, handle, _ = dev
    out, _ = await _run(
        sandbox, handle, "sh", "-c", "command -v go node java cargo mise rg || true"
    )
    if "/go" not in out:
        pytest.skip("this image is not the universal dev image")
    for command, expected in (
        ("node -e 'console.log(6*7)'", "42"),
        ("go version", "go1.27"),
        ("java -version 2>&1 | head -1", "openjdk"),
        ("cargo --version", "cargo 1."),
        ("python3 -c 'print(6*7)'", "42"),
        # Go builds into /tmp and runs the result: this needs a scratch space that can execute files
        (
            'printf \'package main\\nimport "fmt"\\nfunc main(){fmt.Println("go-run-ok")}\\n\' > main.go'
            " && printf 'module m\\n\\ngo 1.21\\n' > go.mod && go run .",
            "go-run-ok",
        ),
    ):
        text, exit_chunk = await _run(sandbox, handle, "sh", "-c", command)
        assert exit_chunk.exit_code == 0 and expected in text, (command, text)
