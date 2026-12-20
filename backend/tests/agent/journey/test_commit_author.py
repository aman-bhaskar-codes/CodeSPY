# ruff: noqa: E501
"""A session's Git commits are by the signed-in person, not by the agent or a placeholder."""

import os

import pytest

from .support import ScriptedTurn, build_world, call

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)


async def test_the_sandbox_is_asked_for_the_signed_in_persons_identity(factory, tmp_path):
    world = await build_world(
        factory,
        tmp_path,
        [
            ScriptedTurn(tool_calls=[call("r1", "read_file", path="src/app.py")]),
            ScriptedTurn(text="ok"),
        ],
        mode="act",
    )
    await world.sql(
        "update principals set subject_key = 'github:4242', display_name = 'octo-cat' where id = :p",
        p=world.ctx.principal_id,
    )
    await world.say("Look at the app")
    specs = [box.spec for box in world.sandbox._live.values()]
    assert [(s.git_author_name, s.git_author_email) for s in specs] == [
        ("octo-cat", "4242+octo-cat@users.noreply.github.com")
    ]
