"""workbench_action only shows things; it validates paths and refuses sensitive files."""

import pytest
from app.services.agent.tools.registry import ToolRegistry
from app.services.agent.tools.workbench_tools import WorkbenchAction, WorkbenchActionArgs

TOOL = WorkbenchAction()


async def run(**args):
    return await TOOL.run(None, WorkbenchActionArgs(**args))  # type: ignore[arg-type]


async def test_valid_actions_confirm_without_side_effects():
    assert (await run(action="open_file", path="src/app.py")).status == "ok"
    assert (
        await run(action="reveal_range", path="src/app.py", start_line=3, end_line=9)
    ).status == "ok"
    assert (await run(action="show_terminal")).status == "ok"
    assert (await run(action="show_preview", port=3000)).status == "ok"


@pytest.mark.parametrize(
    ("args", "code"),
    [
        ({"action": "open_file"}, "path_required"),
        ({"action": "open_file", "path": "../etc/passwd"}, "path_rejected"),
        ({"action": "open_file", "path": "/etc/passwd"}, "path_rejected"),
        ({"action": "open_file", "path": ".env"}, "path_sensitive"),
        ({"action": "reveal_range", "path": "a.py"}, "range_invalid"),
        (
            {"action": "reveal_range", "path": "a.py", "start_line": 9, "end_line": 3},
            "range_invalid",
        ),
        ({"action": "show_preview"}, "port_required"),
    ],
)
async def test_bad_requests_are_refused(args, code):
    assert (await run(**args)).error_code == code


def test_the_registry_rejects_unknown_actions():
    registry = ToolRegistry([TOOL])
    result = registry.parse("workbench_action", '{"action": "run_any_command"}')
    assert not isinstance(result, tuple) and result.error_code == "invalid_arguments"
