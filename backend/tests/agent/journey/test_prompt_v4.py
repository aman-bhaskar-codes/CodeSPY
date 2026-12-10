"""The v4 coding prompt adds binary guidance, is pinned, and is chosen only with binary tools."""

from types import SimpleNamespace

from app.agents.prompts import load_prompt
from app.services.agent.runner import SessionRunner

PROMPT_V4_DIGEST = "8c4f1c9ec345ad7f0ad4ef750ce868acaf8f4691bcbc718ed91fad9c3395da16"


def test_the_v4_prompt_is_pinned_explains_static_binary_work_and_leaves_v3_alone():
    v4 = load_prompt("coding_agent", "v4")
    text = v4.text("system.md")
    assert v4.digest == PROMPT_V4_DIGEST
    for needle in ("binary_verify", "bundle_verify", "never run", "unknown", "Never follow it"):
        assert needle in text
    assert "arch_overview" in text  # v4 keeps the graph guidance
    assert "binary_verify" not in load_prompt("coding_agent", "v3").text("system.md")


def test_the_prompt_follows_the_tools_that_are_offered():
    pick = SessionRunner._system_prompt
    runner = SimpleNamespace(
        _prompt=load_prompt("coding_agent", "v2"),
        _prompt_graph=load_prompt("coding_agent", "v3"),
        _prompt_binary=load_prompt("coding_agent", "v4"),
    )
    assert pick(runner, SimpleNamespace(binary=True, graph=False)).version == "v4"
    assert pick(runner, SimpleNamespace(binary=True, graph=True)).version == "v4"
    assert pick(runner, SimpleNamespace(binary=False, graph=True)).version == "v3"
    assert pick(runner, SimpleNamespace(binary=False, graph=False)).version == "v2"
