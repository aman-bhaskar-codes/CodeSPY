"""The explorer subagent: read tools only, bounded, one result for the main agent."""

import json
from uuid import uuid4

import pytest
from app.adapters.model.scripted import ScriptedAgentModel, ScriptedTurn
from app.adapters.sandbox.fake import FakeSandbox, MappingSnapshots
from app.contracts.workspace import SandboxSpecV1, SnapshotRefV1
from app.ports.agent_model import ModelUnavailable, ModelUsage
from app.services.agent.explorer import MAX_REPORT_BYTES, Explorer
from app.services.agent.tools import (
    DelegateExplore,
    edit_tools,
    exec_tools,
    read_tools,
    tools_for_mode,
)
from app.services.agent.tools.base import ToolContext

FILES = {
    "app/auth.py": b"def login(user):\n    return check(user)\n",
    "app/db.py": b"def check(u):\n    return True\n",
}


async def context():
    snap, org, session = uuid4(), uuid4(), uuid4()
    sandbox = FakeSandbox(MappingSnapshots({snap: FILES}))
    handle = await sandbox.acquire(SandboxSpecV1(org_id=org, session_id=session, image="t:1"))
    await sandbox.materialize(
        handle, SnapshotRefV1(org_id=org, repository_id=uuid4(), snapshot_id=snap)
    )
    return ToolContext(sandbox=sandbox, handle=handle)


def call(i, name, **args):
    return f"e{i}", name, json.dumps(args)


async def test_it_reads_in_parallel_and_reports_what_it_found():
    ctx = await context()
    cheap = ModelUsage(100, 20, 0, 0, 500)
    model = ScriptedAgentModel(
        [
            ScriptedTurn(
                text="Searching.",
                tool_calls=[
                    call(1, "read_file", path="app/auth.py"),
                    call(2, "read_file", path="app/db.py"),
                ],
                usage=cheap,
            ),
            ScriptedTurn(text="login in app/auth.py:1 calls check in app/db.py:1.", usage=cheap),
        ]
    )
    found = await Explorer(model, read_tools(), ctx).explore("where is login handled?")
    assert found.finished and found.steps == 2 and "app/auth.py:1" in found.report
    assert found.cost_micros == 1000 and found.input_tokens == 200
    second = model.requests[1]
    results = [m for m in second.messages if m.role == "tool"]
    assert len(results) == 2 and "def login" in results[0].text and "def check" in results[1].text
    assert model.requests[0].profile == "fast"
    names = {t.name for t in model.requests[0].tools}
    assert "read_file" in names and "delegate_explore" not in names and "apply_patch" not in names


async def test_the_explorer_cannot_edit_or_run_anything_even_if_it_asks():
    ctx = await context()
    model = ScriptedAgentModel(
        [
            ScriptedTurn(
                tool_calls=[
                    call(1, "apply_patch", edits=[]),
                    call(2, "run_command", argv=["ls"]),
                    call(3, "delegate_explore", question="again again"),
                ]
            ),
            ScriptedTurn(text="Nothing to report."),
        ]
    )
    found = await Explorer(model, read_tools(), ctx).explore("anything?")
    answers = [m.text for m in model.requests[1].messages if m.role == "tool"]
    assert len(answers) == 3 and all("no tool named" in a for a in answers)
    assert found.finished


async def test_it_stops_after_its_steps_and_asks_for_what_it_has():
    ctx = await context()
    endless = [ScriptedTurn(tool_calls=[call(i, "list_dir", path=".")]) for i in range(3)]
    model = ScriptedAgentModel([*endless, ScriptedTurn(text="Partial: saw the top directory.")])
    found = await Explorer(model, read_tools(), ctx, max_steps=3).explore("map the repo")
    assert not found.finished and found.steps == 3 and "Partial" in found.report
    assert model.requests[-1].tools == ()  # the last ask offers no tools


async def test_a_huge_report_is_bounded():
    ctx = await context()
    model = ScriptedAgentModel([ScriptedTurn(text="x" * 50_000)])
    found = await Explorer(model, read_tools(), ctx).explore("say a lot")
    assert len(found.report.encode()) <= MAX_REPORT_BYTES + 200


async def test_a_model_failure_reaches_the_caller():
    ctx = await context()
    model = ScriptedAgentModel([ScriptedTurn(fail=ModelUnavailable("model_timeout"))])
    with pytest.raises(ModelUnavailable):
        await Explorer(model, read_tools(), ctx).explore("hello there")


async def test_the_tool_is_offered_in_both_modes_as_a_read_tool_and_reports_its_cost():
    for mode in ("plan", "act"):
        tool = tools_for_mode(mode).tool("delegate_explore")
        assert tool is not None and tool.tool_class == "read" and tool.timeout_seconds > 20
    assert (
        edit_tools().tool("delegate_explore") is None
        and exec_tools().tool("delegate_explore") is None
    )
    ctx = await context()
    model = ScriptedAgentModel([ScriptedTurn(text="Found it.", usage=ModelUsage(10, 5, 0, 0, 700))])
    explorer = Explorer(model, read_tools(), ctx)
    from dataclasses import replace

    result = await tools_for_mode("act").execute(
        replace(ctx, explore=explorer.explore),
        "delegate_explore",
        json.dumps({"question": "where is it?"}),
    )
    assert (
        result.status == "ok"
        and result.content == "Found it."
        and result.data["cost_micros"] == 700
    )


async def test_without_an_explorer_the_tool_says_so():
    ctx = await context()
    result = await DelegateExplore().run(
        ctx, DelegateExplore.args_model(question="anything at all")
    )
    assert result.status == "unavailable" and result.error_code == "no_explorer"
