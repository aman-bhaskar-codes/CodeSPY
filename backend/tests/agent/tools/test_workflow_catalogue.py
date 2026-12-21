import pytest
from app.services.agent.tools import tools_for_mode
from app.services.agent.workflow_shadow import WorkflowRoute, select_workflow


@pytest.mark.parametrize("mode", ["plan", "act"])
@pytest.mark.parametrize("workflow", ["clarify", "preview_check"])
def test_workflows_without_adapters_have_no_tools(mode, workflow):
    registry = tools_for_mode(mode, graph=True, binary=True, workflow=workflow)
    assert registry.specs() == []
    assert registry.parse("run_command", "{}").error_code == "unknown_tool"


@pytest.mark.parametrize(
    ("request_text", "expected"),
    [
        ("Fix this but keep it read only", "reverse_engineer"),
        ("Where is main defined and then fix it?", "clarify"),
        ("Fix main to return 2.", "improve"),
    ],
)
def test_workflow_selection_respects_scope(request_text: str, expected: WorkflowRoute):
    assert select_workflow(request_text) == expected


@pytest.mark.parametrize("workflow", ["evidence_lookup", "reverse_engineer"])
def test_source_workflows_cannot_dispatch_effects(workflow):
    registry = tools_for_mode("act", graph=True, binary=True, workflow=workflow)
    assert registry.tool("read_file") is not None
    for name in ("propose_plan", "apply_patch", "run_command", "run_tests"):
        assert registry.tool(name) is None


@pytest.mark.parametrize("mode", ["plan", "act"])
def test_improve_preserves_mode_catalogue(mode):
    assert tools_for_mode(mode, workflow="improve").specs() == tools_for_mode(mode).specs()


@pytest.mark.parametrize(
    "request_text",
    [
        "Make me a simple to-do app.",
        "Create a file NOTES.md with three bullet points, then run the tests.",
        "Write a function that parses dates",
        "Can you please refactor the auth module?",
        "I want you to add a login page",
        "Set up a Flask server with one endpoint",
        "Please rename Foo to Bar everywhere",
    ],
)
def test_a_plain_request_to_make_or_change_something_gets_the_working_tools(request_text):
    assert select_workflow(request_text) == "improve"


@pytest.mark.parametrize(
    ("request_text", "expected"),
    [
        ("How does the login flow work?", "reverse_engineer"),
        ("Why is the build slow?", "reverse_engineer"),
        ("Can you help with this?", "clarify"),
        ("hello", "clarify"),
        ("Make it read only and tell me how it works", "reverse_engineer"),
    ],
)
def test_questions_read_and_vague_messages_ask_back(request_text, expected):
    assert select_workflow(request_text) == expected
