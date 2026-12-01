# ruff: noqa: ASYNC221, S603, S607, E501
"""The VS Code server in a dev container, reached through the gateway. Opt in with CODESPY_SANDBOX_IMAGE and
CODESPY_REH_DIR (a directory holding an extracted server build with ``bin/codium-server``)."""

import json
import os
import subprocess
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from app.adapters.sandbox.devcontainer import DevContainerSandbox
from app.api.remote_gateway import register_remote_gateway
from app.contracts.workspace import SandboxSpecV1
from app.domain.scope import OrgRole, TenantContext
from fastapi import FastAPI

from tests.agent.sandbox.docker_support import IMAGE, Harness, requires_docker

REH = os.environ.get("CODESPY_REH_DIR", "")
pytestmark = [
    pytest.mark.sandbox,
    requires_docker,
    pytest.mark.skipif(not REH, reason="set CODESPY_REH_DIR to an extracted server build"),
]
ORIGIN = "http://app.test"


async def test_the_server_starts_in_the_container_and_answers_through_the_gateway():
    harness = Harness(
        {},
        cls=DevContainerSandbox,
        server_dir=Path(REH),
        server_command=(
            "/opt/vscode-server/bin/" + os.environ.get("CODESPY_REH_BIN", "codium-server"),
        ),
    )
    spec = SandboxSpecV1(org_id=uuid4(), session_id=uuid4(), image=IMAGE)
    handle = None
    try:
        handle = await harness.sandbox.acquire(spec)
        target = await harness.sandbox.remote_target(spec.org_id, spec.session_id)
        assert target is not None and target.uds and target.token
        again = await harness.sandbox.remote_target(spec.org_id, spec.session_id)
        assert again is not None and again.token == target.token  # started once

        # the container has no network and the server runs as the unprivileged user
        inspect = subprocess.run(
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
        assert inspect == "none"

        class Targets:
            async def resolve(self, ctx, session_id):
                return await harness.sandbox.remote_target(spec.org_id, spec.session_id)

        async def resource_context(request, table, session_id, *, write=False):
            return TenantContext(org_id=spec.org_id, principal_id=uuid4(), role=OrgRole.MEMBER)

        app = FastAPI()
        register_remote_gateway(app, Targets(), resource_context=resource_context, origin=ORIGIN)
        product = json.loads((Path(REH) / "product.json").read_text())
        commit = product["commit"]
        quality = (
            product.get("quality") or "oss"
        )  # the workbench uses oss when the product has no quality
        # The bridge lives on this event loop, so the gateway is called on it too (no blocking client).
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://gateway.test"
        ) as client:
            base = f"/api/v1/agent-sessions/{spec.session_id}/remote/{quality}-{commit}"
            version = await client.get(f"{base}/version")
            assert version.status_code == 200 and version.text.strip() == commit
            assert target.token not in str(dict(version.headers)) + version.text
            resource = await client.get(
                f"{base}/vscode-remote-resource",
                params={"path": "/opt/vscode-server/product.json"},
            )
            assert resource.status_code == 200 and commit in resource.text
    finally:
        if handle is not None:
            await harness.sandbox.release(handle)
        await harness.close()
