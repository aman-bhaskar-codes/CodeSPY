import pytest
from app.services.agent.tools.browser_actions import BrowserAction, BrowserActionsArgs
from pydantic import ValidationError


@pytest.fixture(autouse=True)
def no_linked_files(monkeypatch):
    """These tests are about steps and verdicts, so the page links to nothing unless one says so."""
    from app.services.agent.tools import browser_actions as module

    async def none(*_args):
        return [], []

    monkeypatch.setattr(module, "fetch_resources", none)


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

    async def run(self, html, actions, *, uds=None, resources=()):
        self.resources = list(resources)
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


async def test_the_page_files_reach_the_browser_and_a_missing_one_is_called_out(monkeypatch):
    from types import SimpleNamespace
    from uuid import uuid4

    from app.services.agent.tools import browser_actions as module
    from app.services.agent.tools.browser_actions import SessionBrowserActions
    from app.services.agent.tools.preview_assets import Resource

    async def fake_fetch(*_args):
        return b'<link rel="stylesheet" href="/s.css"><img src="/gone.png">'

    async def fake_resources(*_args):
        return [Resource("/s.css", "text/css", b"body{}")], ["/gone.png"]

    monkeypatch.setattr(module, "fetch_preview", fake_fetch)
    monkeypatch.setattr(module, "fetch_resources", fake_resources)
    renderer = _Renderer(None)
    tool = SessionBrowserActions(
        object(),  # type: ignore[arg-type]
        renderer,  # type: ignore[arg-type]
        SimpleNamespace(),  # type: ignore[arg-type]
        uuid4(),
        5173,
    )
    plan = SimpleNamespace(argv=('[{"action":"observe"}]',))
    result = await tool.run_plan(None, plan)  # type: ignore[arg-type]
    assert [r.path for r in renderer.resources] == ["/s.css"]
    assert result.data["resources"] == 1 and result.data["resources_missing"] == ["/gone.png"]
    assert "/gone.png" in result.content and "look broken" in result.content


@pytest.mark.parametrize("size", ["mobile", "tablet", "desktop"])
def test_the_three_screen_sizes_are_accepted(size):
    assert BrowserAction(action="viewport", value=size).value == size


@pytest.mark.parametrize(
    "bad",
    [
        {"action": "viewport"},
        {"action": "viewport", "value": "watch"},
        {"action": "viewport", "value": "mobile", "role": "button", "name": "x"},
        {"action": "assert_fits", "value": "mobile"},
        {"action": "assert_fits", "role": "heading", "name": "Hi"},
    ],
)
def test_screen_actions_take_only_a_known_size_and_no_target(bad):
    with pytest.raises(ValidationError):
        BrowserAction.model_validate(bad)


REVIEW = {"jpeg": "/9j/4AAQ", "width": 375, "height": 812}


def test_only_a_small_well_formed_picture_from_a_capture_step_is_kept():
    import base64

    from app.services.agent.tools.browser_actions import MAX_REVIEW_BYTES, _review_image

    capture = [BrowserAction(action="capture")]
    good = {"jpeg": base64.b64encode(b"\xff\xd8\xff\xe0abc").decode(), "width": 375, "height": 812}
    kept = _review_image(good, capture)
    assert kept is not None and kept.width == 375 and "375 by 812" in kept.label
    assert _review_image(good, [BrowserAction(action="observe")]) is None  # nothing asked for it
    assert _review_image(None, capture) is None
    assert _review_image({**good, "width": "375"}, capture) is None
    assert _review_image({**good, "height": 9000}, capture) is None
    assert _review_image({**good, "jpeg": "!!!"}, capture) is None
    html = base64.b64encode(b"<html>not an image</html>").decode()
    assert _review_image({**good, "jpeg": html}, capture) is None
    big = base64.b64encode(b"\xff\xd8\xff" + b"x" * MAX_REVIEW_BYTES).decode()
    assert _review_image({**good, "jpeg": big}, capture) is None


def test_capture_takes_no_target_or_value():
    BrowserAction(action="capture")
    with pytest.raises(ValidationError):
        BrowserAction(action="capture", value="mobile")
    with pytest.raises(ValidationError):
        BrowserAction.model_validate({"action": "capture", "role": "heading", "name": "x"})
