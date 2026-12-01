# ruff: noqa: E501, S603, S607, ASYNC240, ASYNC221
"""Network modes of a dev container (DE-5) on real containers. Opt in with CODESPY_SANDBOX_IMAGE; the last test also needs the internet
(set CODESPY_TEST_INTERNET=1): it installs a tiny package through the proxy."""

import os
import subprocess
from uuid import uuid4

import pytest
from app.adapters.sandbox.devcontainer import DevContainerSandbox
from app.contracts.workspace import ExecRequestV1, SandboxSpecV1
from app.ports.sandbox import SandboxStateError

from tests.agent.sandbox.docker_support import IMAGE, Harness, requires_docker

pytestmark = [pytest.mark.sandbox, requires_docker]

# CONNECT through the proxy named in HTTPS_PROXY and print the status line it answers with
VIA_PROXY = """
import os, socket, sys
host, port = sys.argv[1], sys.argv[2]
proxy = os.environ.get("HTTPS_PROXY", "").removeprefix("http://")
name, _, pport = proxy.partition(":")
try:
    s = socket.create_connection((name, int(pport)), 3)
except OSError as e:
    print("PROXY-UNREACHABLE", type(e).__name__); sys.exit(0)
s.sendall(f"CONNECT {host}:{port} HTTP/1.1\\r\\nHost: {host}\\r\\n\\r\\n".encode())
print(s.recv(200).split(b"\\r\\n")[0].decode())
"""
DIRECT = "import socket,sys; socket.create_connection((sys.argv[1], int(sys.argv[2])), 3); print('REACHED')"


async def run(sandbox, handle, *argv):
    out = ""
    async for chunk in sandbox.exec(handle, ExecRequestV1(argv=argv, timeout_s=60)):
        if chunk.kind != "exit":
            out += chunk.text or ""
    return out.strip()


async def via_proxy(sandbox, handle, host, port=443):
    return await run(sandbox, handle, "python3", "-c", VIA_PROXY, host, str(port))


async def direct(sandbox, handle, host, port=443):
    out = await run(
        sandbox, handle, "sh", "-c", f'python3 -c "{DIRECT}" {host} {port} 2>&1 | tail -1'
    )
    return out


def networks():
    return subprocess.run(
        ["docker", "network", "ls", "--format", "{{.Name}}"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()


async def test_off_reaches_nothing_registries_reaches_only_the_proxy_and_off_again_closes_it():
    harness = Harness({}, cls=DevContainerSandbox, egress=True)
    spec = SandboxSpecV1(org_id=uuid4(), session_id=uuid4(), image=IMAGE)
    handle = None
    try:
        handle = await harness.sandbox.acquire(spec)
        assert harness.sandbox.network_mode(handle) == "off"
        # off: no direct route anywhere, and nobody answers at the proxy's name
        assert "REACHED" not in await direct(harness.sandbox, handle, "1.1.1.1")
        assert "PROXY-UNREACHABLE" in await via_proxy(harness.sandbox, handle, "pypi.org")

        assert await harness.sandbox.set_network(handle, "registries") == "registries"
        assert harness.sandbox.network_mode(handle) == "registries"
        # the container itself still has no route out ...
        assert "REACHED" not in await direct(harness.sandbox, handle, "1.1.1.1")
        # ... but the proxy answers, and it refuses everything that is not a listed registry or is not public
        assert "403" in await via_proxy(harness.sandbox, handle, "example.com")
        assert "403" in await via_proxy(harness.sandbox, handle, "169.254.169.254")
        assert "403" in await via_proxy(harness.sandbox, handle, "localhost")
        assert "403" in await via_proxy(
            harness.sandbox, handle, "pypi.org", 80
        )  # a registry, but not on a port the proxy allows
        env = await run(harness.sandbox, handle, "sh", "-c", "echo $HTTPS_PROXY $NO_PROXY")
        assert env == "http://egress:3128 localhost,127.0.0.1,::1"

        assert await harness.sandbox.set_network(handle, "off") == "off"
        assert "PROXY-UNREACHABLE" in await via_proxy(harness.sandbox, handle, "pypi.org")
        with pytest.raises(SandboxStateError):
            await harness.sandbox.set_network(handle, "everything")
        proxies = subprocess.run(
            ["docker", "ps", "-aq", "--filter", f"name=codespy-egress-{spec.session_id}"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
        assert proxies == []
    finally:
        if handle is not None:
            await harness.sandbox.release(handle)
        await harness.close()
    assert (
        f"codespy-net-{spec.session_id}" not in networks()
    )  # release removes the session's network


async def test_one_sessions_proxy_is_not_reachable_from_another_sessions_container():
    harness = Harness({}, cls=DevContainerSandbox, egress=True)
    a = SandboxSpecV1(org_id=uuid4(), session_id=uuid4(), image=IMAGE)
    b = SandboxSpecV1(org_id=uuid4(), session_id=uuid4(), image=IMAGE)
    handles = []
    try:
        ha = await harness.sandbox.acquire(a)
        hb = await harness.sandbox.acquire(b)
        handles += [ha, hb]
        await harness.sandbox.set_network(ha, "registries")
        assert "403" in await via_proxy(harness.sandbox, ha, "example.com")  # A has a proxy
        assert "PROXY-UNREACHABLE" in await via_proxy(
            harness.sandbox, hb, "example.com"
        )  # B does not see it
        assert harness.sandbox.network_mode(hb) == "off"
    finally:
        for h in handles:
            await harness.sandbox.release(h)
        await harness.close()


async def test_without_the_feature_the_container_keeps_no_network_and_modes_are_refused():
    harness = Harness({}, cls=DevContainerSandbox)
    spec = SandboxSpecV1(org_id=uuid4(), session_id=uuid4(), image=IMAGE)
    try:
        handle = await harness.sandbox.acquire(spec)
        with pytest.raises(SandboxStateError):
            await harness.sandbox.set_network(handle, "registries")
        mode = subprocess.run(
            [
                "docker",
                "inspect",
                f"codespy-dev-{spec.session_id}",
                "--format",
                "{{.HostConfig.NetworkMode}}",
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        assert mode == "none"
    finally:
        await harness.close()


@pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_INTERNET") != "1",
    reason="needs the internet: set CODESPY_TEST_INTERNET=1",
)
async def test_a_package_installs_through_the_proxy_in_registries_mode_and_not_in_off():
    harness = Harness({}, cls=DevContainerSandbox, egress=True)
    spec = SandboxSpecV1(org_id=uuid4(), session_id=uuid4(), image=IMAGE)
    handle = None
    try:
        handle = await harness.sandbox.acquire(spec)
        off = await run(
            harness.sandbox,
            handle,
            "sh",
            "-c",
            "pip download six --no-deps -d /tmp/pk --retries 0 --timeout 5 2>&1 | tail -2",
        )
        assert "Successfully" not in off
        await harness.sandbox.set_network(handle, "registries")
        ok = await run(
            harness.sandbox,
            handle,
            "sh",
            "-c",
            "pip download six --no-deps -d /tmp/pk --retries 1 --timeout 20 2>&1 | tail -3; ls /tmp/pk",
        )
        assert ".whl" in ok and "six-" in ok, (
            ok
        )  # the wheel is in the folder: it came through the proxy
        # a host that is not a registry stays out of reach even with the proxy variables set
        assert "403" in await via_proxy(harness.sandbox, handle, "example.com")
    finally:
        if handle is not None:
            await harness.sandbox.release(handle)
        await harness.close()
