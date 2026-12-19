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
