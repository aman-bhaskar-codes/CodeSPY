"""A browser check's review picture reaches the model only when images are on, one at a time."""

import base64
import json
import os

import pytest
from app.adapters.model.scripted import ScriptedTurn
from app.contracts.agent_tools import AgentToolResultV1, ReviewImageV1
from app.services.agent.tools import workspace_tools

from tests.agent.journey.support import build_world, call

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)

JPEG = b"\xff\xd8\xff\xe0" + b"jpegbytes" * 5


def picture(label: str) -> ReviewImageV1:
    return ReviewImageV1(
        label=label,
        jpeg_base64=base64.b64encode(JPEG + label.encode()).decode(),
        width=375,
        height=812,
    )


async def play(factory, tmp_path, monkeypatch, *, images: bool):
    pictures = iter([picture("first view"), picture("second view")])

    async def run(self, ctx, args):
        return AgentToolResultV1(
            status="ok", content="done", data={"review_image": True}, review_image=next(pictures)
        )

    monkeypatch.setattr(workspace_tools.ReadFile, "run", run)
    turns = [
        ScriptedTurn(tool_calls=[call("c1", "read_file", path="src/app.py")]),
        ScriptedTurn(tool_calls=[call("c2", "read_file", path="src/app.py")]),
        ScriptedTurn(text="ok"),
    ]
    world = await build_world(factory, tmp_path, turns)
    world.runner.d.model_images = images
    await world.say("Look")
    return world


def shown(request):
    return {
        m.tool_call_id: [i.label for i in m.images] for m in request.messages if m.role == "tool"
    }


async def test_only_the_newest_review_picture_is_shown_when_images_are_on(
    factory, tmp_path, monkeypatch
):
    world = await play(factory, tmp_path, monkeypatch, images=True)
    _, second, third = world.runner.d.model.requests
    assert shown(second) == {"c1": ["first view"]}
    assert shown(third) == {"c1": [], "c2": ["second view"]}  # the older one is dropped
    assert not any(i.data[:3] != b"\xff\xd8\xff" for m in third.messages for i in m.images)


async def test_with_images_off_the_model_never_sees_a_picture(factory, tmp_path, monkeypatch):
    world = await play(factory, tmp_path, monkeypatch, images=False)
    assert all(not m.images for r in world.runner.d.model.requests for m in r.messages)


async def test_the_picture_is_kept_in_the_journal_and_never_in_events_or_the_receipt(
    factory, tmp_path, monkeypatch
):
    world = await play(factory, tmp_path, monkeypatch, images=True)
    org, sid = world.ctx.org_id, world.session.id
    stored = await world.journal.get(org, sid, "review:c1", "receipt")
    assert stored is not None and stored["label"] == "first view"
    receipt = await world.journal.get(org, sid, "tool:c1", "receipt")
    assert receipt is not None and "review_image" not in json.dumps(receipt["result"]).replace(
        '"review_image": true', ""
    ).replace('"review_image":true', "")
    blob = json.dumps([e.payload for e in await world.events()])
    assert stored["jpeg_base64"] not in blob
    assert await world.journal.count(org, sid, "tool") == 2  # pictures are not tool calls
    assert all(
        not eid.startswith("review:") for eid, _ in await world.journal.receipts(org, sid, "tool")
    )
