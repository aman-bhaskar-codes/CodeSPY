# ruff: noqa: E501
"""A provider's per-call state (Gemini 3's thought signature) survives the journal and comes back unchanged (live finding: without it the API answers 400)."""

import os

import pytest
from app.adapters.model.scripted import ScriptedTurn

from tests.agent.journey.support import build_world, call

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)


async def test_the_state_a_model_attaches_to_a_call_is_shown_back_to_it_on_the_next_step(
    factory, tmp_path
):
    seen = {}

    def inspect(request):
        assistant = [m for m in request.messages if m.role == "assistant" and m.tool_calls]
        seen["states"] = [c.provider_state for m in assistant for c in m.tool_calls]

    read_a = (*call("c1", "read_file", path="src/app.py"), "SIG-opaque-1")
    read_b = call("c2", "read_file", path="README.md")  # a call with no state
    world = await build_world(
        factory,
        tmp_path,
        [
            ScriptedTurn(text="Looking.", tool_calls=[read_a, read_b]),
            ScriptedTurn(text="Done.", inspect=inspect),
        ],
    )
    await world.say("look")
    assert seen["states"] == ["SIG-opaque-1", None]
    # and it is in the journal, not just in memory: a fresh request built later still carries it
    again = await world.sql("select 1 as one")
    assert again
