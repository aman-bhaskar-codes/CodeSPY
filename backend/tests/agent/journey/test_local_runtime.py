# ruff: noqa: E501
"""The local demo agent: its script follows what it is shown, its tests depend on the files, and it can run a whole turn."""

import asyncio
import json
import os

import pytest
from app.contracts.workspace import ExecRequestV1, SandboxSpecV1
from app.ports.agent_model import (
    Finished,
    ModelMessage,
    ModelRequest,
    ModelToolCall,
    ModelToolSpec,
    TextDelta,
    ToolCallRequested,
)
from app.services.agent.local_runtime import (
    AUTH_FILE,
    DEMO_FILES,
    TEST_FILE,
    TOKENS_FILE,
    DemoAgentModel,
    _run,
    build_local_agent,
)
from app.services.agent.tools.runners import parse_junit, split_report

from tests.agent.journey.support import build_world


def act_tools():
    """The edit tool the model is offered in act mode; the demo script follows what it is offered."""
    return [ModelToolSpec("apply_patch", "patch", {})]


def plan_tools():
    return [ModelToolSpec("propose_plan", "plan", {})]


async def turn(*messages: ModelMessage, tools=None) -> tuple[str, list[ModelToolCall]]:
    text, calls = "", []
    async for event in DemoAgentModel().stream(
        ModelRequest("s", list(messages), tools or act_tools(), 1000, "agent")
    ):
        if isinstance(event, TextDelta):
            text += event.text
        elif isinstance(event, ToolCallRequested):
            calls.append(event.call)
        else:
            assert isinstance(event, Finished)
    return text, calls


def assistant(*calls):
    return ModelMessage("assistant", "x", tuple(ModelToolCall(i, n, "{}") for i, n in calls))


def result(text, call_id="c"):
    return ModelMessage("tool", text, tool_call_id=call_id)


USER = ModelMessage("user", "fix it")


async def test_it_starts_by_reading_the_test_and_the_code():
    _, calls = await turn(USER)
    assert [c.name for c in calls] == ["read_file", "read_file"]
    assert [json.loads(c.arguments_json)["path"] for c in calls] == [TEST_FILE, AUTH_FILE]


async def test_it_proposes_a_patch_of_three_edits_over_the_real_hashes():
    _, calls = await turn(USER, assistant(("d1a", "read_file")), result("a"), result("b"))
    [call] = calls
    edits = json.loads(call.arguments_json)["edits"]
    assert [e["path"] for e in edits] == [AUTH_FILE, AUTH_FILE, TOKENS_FILE]
    import hashlib

    assert all(
        e["expected_hash"] == hashlib.sha256(DEMO_FILES[e["path"]]).hexdigest() for e in edits
    )
    assert all(e["search"].encode() in DEMO_FILES[e["path"]] for e in edits)


async def test_in_plan_mode_it_puts_a_plan_after_reading_and_acts_only_once_it_is_approved():
    read = [USER, assistant(("d1a", "read_file")), result("x"), result("y")]
    _, calls = await turn(*read, tools=plan_tools())
    assert [c.name for c in calls] == ["propose_plan"]
    assert len(json.loads(calls[0].arguments_json)["steps"]) == 3
    planned = [*read, assistant(("d2n", "propose_plan")), result("The plan was approved.")]
    _, calls = await turn(*planned)  # now in act mode: the usual script resumes with the patch
    assert [c.name for c in calls] == ["apply_patch"]
    text, calls = await turn(
        *[
            *read,
            assistant(("d2n", "propose_plan")),
            result("[denied] The person rejected the plan."),
        ]
    )
    assert calls == [] and "will not act" in text


async def test_a_refusal_ends_the_turn_with_a_sentence_and_no_tool():
    base = [USER, assistant(("a", "read_file")), result("x"), assistant(("p", "apply_patch"))]
    text, calls = await turn(*base, result("[denied] The person rejected this request."))
    assert calls == [] and "changed nothing" in text


async def test_failing_tests_lead_to_a_second_patch_and_passing_ones_to_an_answer():
    base = [
        USER,
        assistant(("a", "read_file")),
        result("x"),
        assistant(("p", "apply_patch")),
        result("Applied"),
        assistant(("t", "run_tests")),
    ]
    _, calls = await turn(*base, result("pytest: 2 passed, 1 failed, 0 skipped"))
    assert [c.name for c in calls] == ["apply_patch"] and TOKENS_FILE in calls[0].arguments_json
    text, calls = await turn(*base, result("pytest: 3 passed, 0 failed, 0 skipped"))
    assert calls == [] and "pass" in text


async def test_a_new_message_starts_the_script_again_with_new_call_ids():
    messages = [
        USER,
        assistant(("d1a", "read_file")),
        result("x"),
        ModelMessage("assistant", "done"),
        ModelMessage("user", "again"),
    ]
    _, calls = await turn(*messages)
    assert [c.name for c in calls] == ["read_file", "read_file"]
    assert not {c.id for c in calls} & {"d1a"}


def test_the_demo_tests_fail_until_the_lifetime_is_fixed():
    request = ExecRequestV1(argv=("sh", "-c", "x"))
    failing = _run(request, DEMO_FILES)
    assert failing.exit_code == 1
    _, report = split_report(failing.stdout)
    summary = parse_junit(report or "", "pytest")
    assert summary is not None and (summary.passed, summary.failed) == (2, 1)
    fixed = _run(
        request, {**DEMO_FILES, TOKENS_FILE: DEMO_FILES[TOKENS_FILE].replace(b"base - 1", b"base")}
    )
    _, report = split_report(fixed.stdout)
    summary = parse_junit(report or "", "pytest")
    assert (
        fixed.exit_code == 0 and summary is not None and (summary.passed, summary.failed) == (3, 0)
    )


@pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)
async def test_a_whole_session_runs_through_the_local_wiring(factory, tmp_path):
    """Two of three hunks, a failing run, the last hunk, a passing run: the script the browser walks."""
    world = await build_world(factory, tmp_path, [], mode="act")
    local = build_local_agent(factory, bytes(range(32)))
    org, sid = world.ctx.org_id, world.session.id

    async def waiting(kind):
        for _ in range(150):
            found = [
                a
                for a in await local.commands.approvals.pending(org, sid)
                if a.subject_kind == kind
            ]
            if found:
                return found[0]
            await asyncio.sleep(0.1)
        raise AssertionError(f"no {kind} approval appeared; status {await world.status()}")

    try:
        await local.commands.send_message(world.ctx, sid, "Fix the failing test", request_key="k")
        patch = await waiting("patch")
        await local.commands.decide_patch(world.ctx, sid, patch.subject_ref, "apply", ["h1", "h2"])
        run = await waiting("tool_call")
        await local.commands.resolve_approval(world.ctx, sid, run.approval_id, "approved")
        second = await waiting("patch")
        assert second.approval_id != patch.approval_id
        await local.commands.decide_patch(world.ctx, sid, second.subject_ref, "apply")
        again = await waiting("tool_call")
        assert again.approval_id != run.approval_id
        await local.commands.resolve_approval(world.ctx, sid, again.approval_id, "approved")
        for _ in range(150):
            if await world.status() == "idle":
                break
            await asyncio.sleep(0.1)
    finally:
        await local.scheduler.aclose()
    assert await world.status() == "idle"
    events = await world.events()
    assert [e.payload["decision"] for e in events if e.type == "diff.decided"] == [
        "partially_applied",
        "applied",
    ]
    results = [e.payload for e in events if e.type == "test.result"]
    assert [(r["failed"], r["passed"]) for r in results] == [(1, 2), (0, 3)]
    handle = await local.sandbox.acquire(
        SandboxSpecV1(org_id=org, session_id=sid, image="local-demo")
    )
    assert b"base - 1" not in await local.sandbox.read_bytes(handle, TOKENS_FILE)
    assert b"now >= exp" in await local.sandbox.read_bytes(handle, AUTH_FILE)


async def test_an_injected_model_replaces_the_demo_one_and_the_real_tools_fit_gemini(
    factory, tmp_path
):
    """The loop offers its real tools to whatever model it is given; Gemini's request must accept them all."""
    from app.adapters.model.gemini_agent import build_body
    from app.adapters.model.scripted import ScriptedAgentModel, ScriptedTurn

    world = await build_world(factory, tmp_path, [], mode="act")
    model = ScriptedAgentModel([ScriptedTurn(text="hello from the injected model")])
    local = build_local_agent(factory, bytes(range(32)), model=model)
    org, sid = world.ctx.org_id, world.session.id
    try:
        await local.commands.send_message(world.ctx, sid, "hi", request_key="k")
        for _ in range(100):
            if model.requests:
                break
            await asyncio.sleep(0.1)
        assert model.requests, "the injected model was never asked"
        request = model.requests[0]
        assert {t.name for t in request.tools} >= {"read_file", "apply_patch", "run_command"}
        body = build_body(request)  # every real tool schema goes through
        names = [d["name"] for d in body["tools"][0]["functionDeclarations"]]
        assert names and all(0 < len(n) <= 64 and n.replace("_", "").isalnum() for n in names)
        json.dumps(body)
        assert org and sid
    finally:
        await local.scheduler.aclose()
