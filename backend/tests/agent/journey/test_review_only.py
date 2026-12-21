"""A review reads and reports: no way to change the tree is offered, and it stays as it was."""

import os

import pytest

from .support import ScriptedTurn, build_world, patch_call

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)


async def test_a_review_request_leaves_the_workspace_exactly_as_it_was(factory, tmp_path):
    world = await build_world(
        factory,
        tmp_path,
        [
            ScriptedTurn(
                tool_calls=[patch_call("sneaky")]
            ),  # a model that tries to fix as it reviews
            ScriptedTurn(text="Findings: none that I could confirm."),
        ],
        mode="act",
    )
    world.deps.local_workflow_routing = True
    await world.commands.set_take_over(world.ctx, world.session.id, True)
    await world.say("Review my changes")

    first = world.model.requests[0]
    offered = {tool.name for tool in first.tools}
    assert {"git_diff", "read_file"} <= offered
    assert not offered & {"apply_patch", "create_file", "delete_path", "move_path", "run_command"}
    assert "show the failure" not in first.system  # not a repair
    events = await world.events()
    assert not [e for e in events if e.type in {"diff.proposed", "diff.applied"}]
    head = await world.workspaces.head(
        await world.workspaces.open(
            world.ctx, world.session.id, world.session.repository_id, world.session.snapshot_id
        )
    )
    assert head == 0
    # The review guide, not the tracing guide, is what the model was told to follow.
    assert "Do not rewrite code during a review" in first.system
