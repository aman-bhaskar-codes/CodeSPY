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


class _Renderer:
    def __init__(self, failure):
        self.failure = failure

    async def run(self, html, actions, *, uds=None):
        return {
            "outcomes": ["click"],
            "text": "page",
            "failure": self.failure,
            "blocked": 0,
            "errors": 0,
            "frames": [],
        }


@pytest.mark.parametrize(
    ("reason", "expected"),
    [
        ("left_page", "preventDefault"),
        ("not_found", "label text"),
        ("something_else", None),
    ],
)
async def test_a_failed_step_says_why_in_words_the_agent_can_act_on(monkeypatch, reason, expected):
    from types import SimpleNamespace
    from uuid import uuid4

    from app.services.agent.tools import browser_actions as module
    from app.services.agent.tools.browser_actions import SessionBrowserActions

    async def fake_fetch(*_args):
        return b"<html></html>"

    monkeypatch.setattr(module, "fetch_preview", fake_fetch)
    failure = {"index": 1, "action": "reload", "role": None, "name": None, "reason": reason}
    tool = SessionBrowserActions(
        object(),  # type: ignore[arg-type]
        _Renderer(failure),  # type: ignore[arg-type]
        SimpleNamespace(),  # type: ignore[arg-type]
        uuid4(),
        5173,
    )
    actions = '[{"action":"observe"},{"action":"reload"}]'
    plan = SimpleNamespace(argv=(actions,))
    result = await tool.run_plan(None, plan)  # type: ignore[arg-type]
    assert result.status == "invalid"
    assert "failed at step 2: reload" in result.summary
    if expected:
        assert expected in result.summary
    else:
        assert result.summary.endswith("reload.")


async def test_a_missing_control_lists_the_ones_that_exist(monkeypatch):
    from types import SimpleNamespace
    from uuid import uuid4

    from app.services.agent.tools import browser_actions as module
    from app.services.agent.tools.browser_actions import SessionBrowserActions

    async def fake_fetch(*_args):
        return b"<html></html>"

    monkeypatch.setattr(module, "fetch_preview", fake_fetch)
    failure = {
        "index": 1,
        "action": "fill",
        "role": "textbox",
        "name": "Task",
        "reason": "not_found",
        "controls": '- textbox "New task"\n- button "Add"',
    }
    tool = SessionBrowserActions(
        object(),  # type: ignore[arg-type]
        _Renderer(failure),  # type: ignore[arg-type]
        SimpleNamespace(),  # type: ignore[arg-type]
        uuid4(),
        5173,
    )
    actions = '[{"action":"observe"},{"action":"fill","role":"textbox","name":"Task","value":"x"}]'
    result = await tool.run_plan(None, SimpleNamespace(argv=(actions,)))  # type: ignore[arg-type]
    assert result.status == "invalid"
    assert 'button "Add"' in result.content
