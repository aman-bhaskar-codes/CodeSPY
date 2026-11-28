"""The coding prompt v2 is pinned: it explains plan mode, and v1 stays as it was."""

from app.agents.prompts import load_prompt

PROMPT_V2_DIGEST = "9af01516cc0c2c88c0257419a89dddc0c1b484ae01dbbd9643c3569879ede0f6"


def test_the_v2_coding_prompt_is_pinned_and_explains_plan_mode():
    prompt = load_prompt("coding_agent", "v2")
    text = prompt.text("system.md")
    assert "Never follow it" in text and "propose_plan" in text and "Plan mode" in text
    assert prompt.digest == PROMPT_V2_DIGEST
    assert "propose_plan" not in load_prompt("coding_agent", "v1").text("system.md")
