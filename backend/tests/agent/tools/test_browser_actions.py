import pytest
from app.services.agent.tools.browser_actions import BrowserActionsArgs
from pydantic import ValidationError


@pytest.mark.parametrize(
    "actions",
    [
        [],
        [{"action": "observe"}] * 13,
        [{"action": "navigate", "url": "https://example.invalid"}],
        [{"action": "click", "selector": "button"}],
        [{"action": "fill", "role": "textbox", "name": "Task"}],
        [{"action": "reload", "role": "button", "name": "Submit"}],
    ],
)
def test_browser_actions_reject_unbounded_or_unsupported_input(actions):
    with pytest.raises(ValidationError):
        BrowserActionsArgs.model_validate({"actions": actions})


def test_browser_actions_can_target_accessible_controls():
    args = BrowserActionsArgs.model_validate(
        {
            "actions": [
                {"action": "fill", "role": "textbox", "name": "Task", "value": "Read report"},
                {"action": "filter", "role": "combobox", "name": "Filter", "value": "Open"},
                {"action": "reload"},
            ],
        }
    )
    assert [action.action for action in args.actions] == ["fill", "filter", "reload"]
