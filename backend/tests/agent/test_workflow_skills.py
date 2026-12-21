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


@pytest.mark.parametrize(
    "request_text",
    ["Make me a portfolio website", "Create a simple notes app", "I want a blog with search"],
)
def test_a_plain_request_to_make_something_selects_the_starter_guide(request_text):
    assert workflow_skills.workflow_skill("improve", request_text)


@pytest.mark.parametrize(
    "request_text",
    [
        "Make the button blue",
        "Create a file NOTES.md with three bullets",
        "Make it faster",
        "Can you write a test for login?",
        "Create a function that parses dates",
    ],
)
def test_a_change_to_something_that_exists_does_not_select_the_starter_guide(request_text):
    assert not workflow_skills.workflow_skill("improve", request_text)


@pytest.mark.parametrize(
    "request_text",
    [
        "Review my changes",
        "Please review the diff before I commit",
        "Can you audit the login code?",
        "Code review the auth module",
    ],
)
def test_a_review_request_is_read_only_and_gets_the_review_guide(request_text):
    from app.services.agent.workflow_shadow import local_workflow_route, select_workflow

    assert local_workflow_route(request_text) == "reverse_engineer"
    assert select_workflow(request_text) == "reverse_engineer"
    assert workflow_skills.workflow_skill_name("reverse_engineer", request_text) == "review-changes"


def test_review_and_fix_in_one_request_asks_what_is_wanted_and_tracing_is_unchanged():
    from app.services.agent.workflow_shadow import select_workflow

    assert select_workflow("Review my changes and fix the problems") == "clarify"
    assert workflow_skills.workflow_skill_name("reverse_engineer", "Trace the login flow") == (
        "trace-feature"
    )
