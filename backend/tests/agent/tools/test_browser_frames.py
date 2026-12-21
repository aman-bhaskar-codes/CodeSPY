import base64
from uuid import uuid4

import pytest
from app.adapters.sandbox.browser_actions import MAX_FRAME_BYTES, _clean_frames
from app.services.agent.tools.browser_actions import BrowserAction, step_label

JPEG = b"\xff\xd8\xff\xe0" + b"x" * 100


def encode(data: bytes) -> str:
    return base64.b64encode(data).decode()


def test_only_well_formed_small_pictures_for_real_steps_are_kept():
    good = {"index": 0, "jpeg": encode(JPEG)}
    raw = [
        good,
        {"index": 5, "jpeg": encode(JPEG)},  # no such step
        {"index": 1, "jpeg": encode(b"<html>not an image</html>")},
        {"index": 1, "jpeg": encode(JPEG + b"x" * MAX_FRAME_BYTES)},  # too big
        {"index": 1, "jpeg": "!!!not base64"},
        {"index": "1", "jpeg": encode(JPEG)},
        "junk",
    ]
    assert _clean_frames(raw, actions=2) == [good]
    assert _clean_frames(None, actions=2) == []
    assert _clean_frames({"index": 0}, actions=2) == []


def test_at_most_twelve_pictures_are_kept():
    raw = [{"index": 0, "jpeg": encode(JPEG)}] * 30
    assert len(_clean_frames(raw, actions=12)) == 12


@pytest.mark.parametrize(
    ("action", "label"),
    [
        (
            {"action": "fill", "role": "textbox", "name": "Task", "value": "hunter2-token"},
            "1. Type into the Task textbox",
        ),
        ({"action": "click", "role": "button", "name": "Add task"}, "1. Click the Add task button"),
        ({"action": "reload"}, "1. Reload the page"),
        ({"action": "viewport", "value": "mobile"}, "1. Switch to a mobile screen"),
        ({"action": "assert_fits"}, "1. Check nothing spills past the screen width"),
    ],
)
def test_step_labels_describe_the_step_and_never_the_typed_value(action, label):
    text = step_label(0, BrowserAction.model_validate(action))
    assert text == label
    assert "hunter2" not in text
    assert uuid4().hex not in text
