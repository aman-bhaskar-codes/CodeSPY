# ruff: noqa: E501
"""A session's network mode on a real dev container, through the service the route uses, with the audit trail (DE-5). Opt in with CODESPY_SANDBOX_IMAGE and the schema head."""

import os

import pytest
from app.adapters.sandbox.devcontainer import DevContainerSandbox
from app.contracts.workspace import ExecRequestV1
from app.services.agent.audit import AuditLog
from app.services.agent.network import NetworkService, NetworkUnavailable

from tests.agent.journey.support import build_world
from tests.agent.sandbox.docker_support import IMAGE, Harness, requires_docker

pytestmark = [
    pytest.mark.sandbox,
    requires_docker,
    pytest.mark.skipif(
        os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head", reason="requires schema head"
    ),
]


async def test_switching_the_mode_changes_what_the_container_can_reach_and_is_audited(
    factory, tmp_path
):
    harness: list[Harness] = []

    def make(snapshot, files):
        h = Harness({snapshot: files}, cls=DevContainerSandbox, egress=True)
        harness.append(h)
        return h.sandbox

    try:
        world = await build_world(
            factory, tmp_path, [], mode="act", make_sandbox=make, image=IMAGE, audit=AuditLog()
        )
        service = NetworkService(world.commands)
        assert await service.current(world.ctx, world.session.id) == "off"
        assert await service.switch(world.ctx, world.session.id, "registries") == "registries"
        assert await service.current(world.ctx, world.session.id) == "registries"

        workspace = await world.workspaces.open(
            world.ctx, world.session.id, world.session.repository_id, world.session.snapshot_id
        )
        out = ""
        async for chunk in world.sandbox.exec(
            workspace.handle, ExecRequestV1(argv=("sh", "-c", "echo $HTTPS_PROXY"), timeout_s=20)
        ):
            out += chunk.text or "" if chunk.kind != "exit" else ""
        assert out.strip() == "http://egress:3128"

        assert await service.switch(world.ctx, world.session.id, "off") == "off"
        assert (
            await service.switch(world.ctx, world.session.id, "off") == "off"
        )  # no change: no second entry
        with pytest.raises(NetworkUnavailable):
            await service.switch(
                world.ctx, world.session.id, "org"
            )  # the organisation's allowlist has no store yet
        rows = await world.sql(
            "select kind, subject, detail from agent_audit_events where kind = 'network.mode_changed' order by seq"
        )
        assert [(r["subject"]) for r in rows] == ["registries", "off"], rows
        assert rows[0]["detail"] == {"from": "off", "to": "registries"} or "registries" in str(
            rows[0]["detail"]
        )
    finally:
        for h in harness:
            await h.close()
