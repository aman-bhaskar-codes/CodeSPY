import pytest
from app.agents import workflow_skills
from app.agents.prompts import PromptError


def test_guides_are_loaded_only_for_matching_workflows_and_tools():
    pick = workflow_skills.workflow_skill
    assert "entry point" in pick("reverse_engineer", "Trace the signup flow")
    assert "starter" in pick("improve", "Build a tracker")
    assert "smallest relevant code path" in pick("improve", "Fix the failing test")
    assert not pick("preview_check", "Check port 3000")
    assert "accessible controls" in pick(
        "preview_check", "Check port 3000", browser_actions_available=True
    )
    assert not pick("clarify", "Build a tracker")
    assert not pick("improve", "Change the label")


def test_modified_bundled_instruction_is_refused(monkeypatch):
    workflow_skills.load_skill_definition.cache_clear()
    monkeypatch.setitem(workflow_skills.DIGESTS, "trace-feature", "0" * 64)
    with pytest.raises(PromptError, match="pinned revision"):
        workflow_skills.workflow_skill("reverse_engineer", "Trace the entry point")
