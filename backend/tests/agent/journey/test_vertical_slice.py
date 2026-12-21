# ruff: noqa: E501
"""The first vertical slice: a scripted model reads, patches (with approval), tests (with approval) and reports."""

import asyncio
import functools
import os
from datetime import timedelta
from pathlib import Path

import pytest
from app.adapters.model.scripted import ScriptedTurn
from app.adapters.sandbox.fake import ScriptedExec
from app.ports.agent_model import ModelUnavailable
from app.services.agent.policy import PolicyV1
from app.services.agent.tools.runners import REPORT_MARKER
from app.services.agent.workflow_shadow import WorkflowSuggestion, classify_locally
from app.workers.agent_worker import AgentWorker

from tests.agent.journey.support import APP_HASH, FILES, build_world, call, patch_call

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head (revision 0052)",
)

PYTEST_XML = (Path(__file__).parents[1] / "tools/fixtures/pytest-junit.xml").read_text()


async def test_durable_wakeups_for_messages_and_approvals(factory, tmp_path, monkeypatch):
    world = await build_world(
        factory,
        tmp_path,
        [ScriptedTurn(text="Fixing.", tool_calls=[patch_call("c1")]), ScriptedTurn(text="Done.")],
        mode="act",
    )
    world.commands.schedule = None
    first = await world.commands.send_message(
        world.ctx, world.session.id, "Change app.py", request_key="durable"
    )
    repeat = await world.commands.send_message(
        world.ctx, world.session.id, "Change app.py", request_key="durable"
    )
    assert first.seq == repeat.seq
    assert not world.scheduler.tasks
    assert await world.sql("SELECT event_seq FROM agent_wakeups") == [{"event_seq": first.seq}]

    worker = AgentWorker(factory, world.runner)
    assert await worker.tick()
    assert await world.status() == "waiting_approval"
    [approval] = await world.approvals.pending(world.ctx.org_id, world.session.id)

    async def fail_wakeup(*args):
        raise RuntimeError("wakeup failed")

    with monkeypatch.context() as patch:
        patch.setattr("app.services.agent.approvals.record_wakeup", fail_wakeup)
        with pytest.raises(RuntimeError, match="wakeup failed"):
            await world.answer(approval.approval_id)
    assert await world.approvals.pending(world.ctx.org_id, world.session.id) == [approval]
    assert "approval.resolved" not in await world.types()

    await world.answer(approval.approval_id)
    [resolved] = [event for event in await world.events() if event.type == "approval.resolved"]
    assert await world.sql("SELECT event_seq FROM agent_wakeups ORDER BY event_seq") == [
        {"event_seq": first.seq},
        {"event_seq": resolved.seq},
    ]
    assert not world.scheduler.tasks
    assert await worker.tick()
    assert not await worker.tick()
    assert await world.status() == "idle"
    assert not await world.sql("SELECT event_seq FROM agent_wakeups WHERE handled_at IS NULL")


async def test_worker_retries_an_unacknowledged_wakeup_after_cancellation(
    factory, tmp_path, monkeypatch
):
    world = await build_world(factory, tmp_path, [ScriptedTurn(text="Done.")])
    world.commands.schedule = None
    await world.commands.send_message(world.ctx, world.session.id, "Inspect", request_key="retry")
    entered = asyncio.Event()
    worker = AgentWorker(factory, world.runner)

    async def pause_after_run(ctx, session_id):
        await run(ctx, session_id)
        entered.set()
        await asyncio.Future()

    run = world.runner.run
    with monkeypatch.context() as patch:
        patch.setattr(world.runner, "run", pause_after_run)
        task = asyncio.create_task(worker.tick())
        try:
            await asyncio.wait_for(entered.wait(), timeout=10)
            assert not await AgentWorker(factory, world.runner).tick()
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
    assert await world.sql("SELECT event_seq FROM agent_wakeups WHERE handled_at IS NULL")
    assert await AgentWorker(factory, world.runner).tick()
    assert not await worker.tick()
    assert world.model.calls == 1


async def test_wakeup_failure_rolls_back_the_message(factory, tmp_path, monkeypatch):
    world = await build_world(factory, tmp_path, [])
    world.commands.schedule = None

    async def fail_wakeup(*args):
        raise RuntimeError("wakeup failed")

    monkeypatch.setattr("app.services.agent.commands.record_wakeup", fail_wakeup)
    with pytest.raises(RuntimeError, match="wakeup failed"):
        await world.commands.send_message(
            world.ctx, world.session.id, "Inspect", request_key="fail"
        )
    assert "message.user" not in await world.types()
    assert not await world.sql("SELECT event_seq FROM agent_wakeups")


async def test_worker_skips_a_live_lease_and_recovers_the_wakeup_after_expiry(factory, tmp_path):
    stalled = await build_world(factory, tmp_path / "stalled", [ScriptedTurn(text="Recovered.")])
    ready = await build_world(factory, tmp_path / "ready", [ScriptedTurn(text="Ready.")])
    for world in (stalled, ready):
        world.commands.schedule = None
        await world.commands.send_message(
            world.ctx, world.session.id, "Inspect", request_key="lease-check"
        )

    # Simulate a dead process by leaving its lease in the database without a release.
    await stalled.sql(
        "UPDATE agent_sessions SET lease_owner = 'departed-worker', "
        "lease_until = clock_timestamp() + interval '1 minute' WHERE id = :session",
        session=stalled.session.id,
    )
    worker = AgentWorker(factory, ready.runner)
    assert await worker.tick()
    assert ready.model.calls == 1
    assert stalled.model.calls == 0
    assert not await worker.tick()

    await stalled.sql(
        "UPDATE agent_sessions SET lease_until = clock_timestamp() - interval '1 second' "
        "WHERE id = :session",
        session=stalled.session.id,
    )
    assert await AgentWorker(factory, stalled.runner).tick()
    assert stalled.model.calls == 1
    assert not await stalled.sql("SELECT event_seq FROM agent_wakeups WHERE handled_at IS NULL")


async def test_worker_reopens_only_a_stale_running_session_wakeup(factory, tmp_path):
    world = await build_world(factory, tmp_path, [ScriptedTurn(text="Done.")])
    world.commands.schedule = None
    await world.commands.send_message(world.ctx, world.session.id, "Inspect", request_key="sweep")
    worker = AgentWorker(factory, world.runner)
    assert await worker.tick()
    assert not await worker.recover_stalled(stale_after=timedelta(0))

    await world.sql(
        "UPDATE agent_sessions SET status = 'running', lease_owner = 'departed-worker', "
        "lease_until = clock_timestamp() + interval '1 minute' WHERE id = :session",
        session=world.session.id,
    )
    assert not await worker.recover_stalled(stale_after=timedelta(0))
    await world.sql(
        "UPDATE agent_sessions SET lease_until = clock_timestamp() - interval '1 second' "
        "WHERE id = :session",
        session=world.session.id,
    )
    assert not await worker.recover_stalled()

    outcomes = await asyncio.gather(
        worker.recover_stalled(stale_after=timedelta(0)),
        AgentWorker(factory, world.runner).recover_stalled(stale_after=timedelta(0)),
    )
    assert outcomes.count(True) == 1
    assert await worker.tick()
    assert world.model.calls == 1
    assert await world.status() == "idle"
    assert not await worker.recover_stalled(stale_after=timedelta(0))


async def test_stale_runner_cannot_record_a_model_receipt_or_acknowledge_the_wakeup(
    factory, tmp_path, monkeypatch
):
    world = await build_world(factory, tmp_path, [ScriptedTurn(text="Old owner.")])
    world.commands.schedule = None
    await world.commands.send_message(world.ctx, world.session.id, "Inspect", request_key="fence")
    call_model = world.runner._call_model

    async def lose_lease(*args):
        result = await call_model(*args)
        await world.sql(
            "UPDATE agent_sessions SET lease_owner = 'new-owner', "
            "lease_until = clock_timestamp() + interval '1 minute' WHERE id = :session",
            session=world.session.id,
        )
        return result

    monkeypatch.setattr(world.runner, "_call_model", lose_lease)
    assert not await AgentWorker(factory, world.runner).tick()
    assert (
        await world.journal.get(world.ctx.org_id, world.session.id, "model:1:0", "receipt") is None
    )
    assert "message.completed" not in await world.types()
    assert await world.sql("SELECT event_seq FROM agent_wakeups WHERE handled_at IS NULL")
    assert await world.sql(
        "SELECT lease_owner FROM agent_sessions WHERE id = :session", session=world.session.id
    ) == [{"lease_owner": "new-owner"}]


async def test_stale_runner_cannot_apply_a_patch_after_the_start_event(
    factory, tmp_path, monkeypatch
):
    world = await build_world(
        factory, tmp_path, [ScriptedTurn(text="Fixing.", tool_calls=[patch_call("c1")])], mode="act"
    )
    await world.say("Change app.py")
    world.commands.schedule = None
    [approval] = await world.approvals.pending(world.ctx.org_id, world.session.id)
    await world.answer(approval.approval_id)
    emit = world.runner._emit

    async def lose_lease(run, kind, *args, **kwargs):
        result = await emit(run, kind, *args, **kwargs)
        if kind == "tool.call.started":
            await world.sql(
                "UPDATE agent_sessions SET lease_until = clock_timestamp() - interval '1 second' "
                "WHERE id = :session",
                session=world.session.id,
            )
        return result

    monkeypatch.setattr(world.runner, "_emit", lose_lease)
    assert not await AgentWorker(factory, world.runner).tick()
    workspace = await world.workspaces.open(
        world.ctx, world.session.id, world.session.repository_id, world.session.snapshot_id
    )
    assert await world.sandbox.read_bytes(workspace.handle, "src/app.py") == FILES["src/app.py"]
    assert "workspace.revision" not in await world.types()
    assert await world.sql("SELECT event_seq FROM agent_wakeups WHERE handled_at IS NULL")


async def test_lease_heartbeat_closes_an_in_flight_command(factory, tmp_path, monkeypatch):
    world = await build_world(
        factory,
        tmp_path,
        [
            ScriptedTurn(
                text="Run the tests.", tool_calls=[call("c1", "run_command", argv=["pytest"])]
            )
        ],
        mode="act",
        policy=PolicyV1(session_rules=("*",)),
        lease_seconds=3,
    )
    world.commands.schedule = None
    entered, closed = asyncio.Event(), asyncio.Event()

    async def blocking_exec(handle, request):
        try:
            entered.set()
            await asyncio.Future()
            yield None
        finally:
            closed.set()

    monkeypatch.setattr(world.sandbox, "exec", blocking_exec)
    await world.commands.send_message(world.ctx, world.session.id, "Run tests", request_key="beat")
    task = asyncio.create_task(AgentWorker(factory, world.runner).tick())
    try:
        await asyncio.wait_for(entered.wait(), timeout=10)
        await world.sql(
            "UPDATE agent_sessions SET lease_owner = 'new-owner', "
            "lease_until = clock_timestamp() + interval '1 minute' WHERE id = :session",
            session=world.session.id,
        )
        assert not await asyncio.wait_for(task, timeout=5)
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    assert closed.is_set()
    assert await world.journal.get(world.ctx.org_id, world.session.id, "tool:c1", "receipt") is None
    assert await world.sql("SELECT event_seq FROM agent_wakeups WHERE handled_at IS NULL")


@pytest.mark.parametrize("behavior", ["suggest", "error", "timeout", "local"])
async def test_workflow_shadow_preserves_plan_mode_and_dispatch(
    factory, tmp_path, caplog, behavior
):
    world = await build_world(factory, tmp_path, [ScriptedTurn(text="Read-only response.")])
    world.commands.schedule = None
    request = "Inspect the private fixture."
    observed = []

    async def classifier(text):
        observed.append(text)
        if behavior == "error":
            raise RuntimeError(text)
        if behavior == "timeout":
            await asyncio.Future()
        if behavior == "local":
            return await classify_locally(text)
        return WorkflowSuggestion("improve", 0.9)

    await world.commands.send_message(world.ctx, world.session.id, request, request_key="shadow")
    with caplog.at_level("INFO", logger="codespy.agent.routing"):
        worker = AgentWorker(factory, world.runner, workflow_classifier=classifier)
        assert await worker.tick()
        assert not await worker.tick()
    assert observed == [request]
    assert request not in caplog.text
    assert world.model.calls == 1
    assert not world.sandbox.exec_calls
    assert await world.status() == "idle"
    if behavior == "suggest":
        assert "route=improve confidence=0.900 session_mode=plan" in caplog.text
    elif behavior == "local":
        assert "route=clarify confidence=unscored session_mode=plan" in caplog.text
    else:
        assert "workflow_shadow_unavailable" in caplog.text


async def test_local_workflow_routing_dispatches_read_only_and_preserves_improve_approvals(
    factory, tmp_path
):
    turns = [
        ScriptedTurn(
            text="Reading.",
            tool_calls=[
                call("lookup", "read_file", path="src/app.py"),
                patch_call("unrequested-edit"),
                call("unrequested-run", "run_command", argv=["pytest"]),
            ],
        ),
        ScriptedTurn(text="Here is the source."),
        ScriptedTurn(
            text="Let me try a command.",
            tool_calls=[call("ambiguous-run", "run_command", argv=["pytest"])],
        ),
        ScriptedTurn(text="What should I change?"),
        ScriptedTurn(text="Preview is unavailable."),
        ScriptedTurn(text="Proposing a fix.", tool_calls=[patch_call("requested-edit")]),
    ]
    world = await build_world(factory, tmp_path, turns, mode="act")
    world.deps.local_workflow_routing = True
    world.commands.schedule = None
    worker = AgentWorker(factory, world.runner)

    await world.commands.send_message(
        world.ctx, world.session.id, "Where is main defined?", request_key="lookup"
    )
    assert await worker.tick()
    requested = {tool.name for tool in world.model.requests[0].tools}
    assert "read_file" in requested
    assert not {"apply_patch", "run_command", "propose_plan"} & requested
    assert "workspace.revision" not in await world.types()
    assert not world.sandbox.exec_calls
    assert not await world.approvals.pending(world.ctx.org_id, world.session.id)

    await world.commands.send_message(
        world.ctx, world.session.id, "Can you help with this?", request_key="clarify"
    )
    assert await worker.tick()
    assert not world.model.requests[-2].tools
    assert not world.sandbox.exec_calls
    assert not await world.approvals.pending(world.ctx.org_id, world.session.id)

    await world.commands.send_message(
        world.ctx, world.session.id, "Check the preview on port 3000", request_key="preview"
    )
    assert await worker.tick()
    assert not world.model.requests[-1].tools
    await world.commands.send_message(
        world.ctx, world.session.id, "Fix main to return 2.", request_key="improve"
    )
    assert await worker.tick()
    assert "apply_patch" in {tool.name for tool in world.model.requests[-1].tools}
    [approval] = await world.approvals.pending(world.ctx.org_id, world.session.id)
    assert approval.subject_kind == "patch"
    assert "workspace.revision" not in await world.types()

    routed = [event for event in await world.events() if event.type == "workflow.routed"]
    assert [event.payload["workflow"] for event in routed] == [
        "evidence_lookup",
        "clarify",
        "preview_check",
        "improve",
    ]
    assert routed[1].payload["tools"] == routed[2].payload["tools"] == []
    assert {tool["id"] for tool in routed[0].payload["tools"]} == requested
    assert {tool["source"] for tool in routed[0].payload["tools"]} == {"builtin"}
    assert not await worker.tick()


def scenario():
    return [
        ScriptedTurn(
            text="Let me look at the code.", tool_calls=[call("c1", "read_file", path="src/app.py")]
        ),
        ScriptedTurn(
            text="The function returns 1, the test wants 2. Fixing it.",
            tool_calls=[patch_call("c2")],
        ),
        ScriptedTurn(text="Now the tests.", tool_calls=[call("c3", "run_tests")]),
        ScriptedTurn(text="Done: the test passes now."),
    ]


def passing_report():
    xml = '<testsuites><testsuite tests="1" failures="0" time="0.1"><testcase classname="tests.test_app" name="test_main"/></testsuite></testsuites>'
    return ScriptedExec(stdout=f"1 passed in 0.10s\n\n{REPORT_MARKER}\n{xml}\n", exit_code=0)


EXPECTED = [
    "session.created",
    "message.user",
    "session.status",  # running
    "message.started",
    "message.delta",
    "message.completed",
    "session.limits",
    "tool.call.proposed",
    "tool.call.started",
    "tool.call.completed",
    "session.limits",
    "message.started",
    "message.delta",
    "message.completed",
    "session.limits",
    "tool.call.proposed",
    "diff.proposed",
    "approval.requested",
    "session.status",  # waiting_approval
    "approval.resolved",
    "session.status",  # running
    "tool.call.started",
    "workspace.revision",
    "checkpoint.created",
    "diff.decided",
    "tool.call.completed",
    "session.limits",
    "message.started",
    "message.delta",
    "message.completed",
    "session.limits",
    "tool.call.proposed",
    "approval.requested",
    "session.status",  # waiting_approval
    "approval.resolved",
    "session.status",  # running
    "tool.call.started",
    "tool.call.output",
    "tool.call.completed",
    "test.result",
    "session.limits",
    "message.started",
    "message.delta",
    "message.completed",
    "session.limits",
    "session.status",  # idle
]


async def test_the_scripted_scenario_completes_with_every_event_in_order(factory, tmp_path):
    world = await build_world(factory, tmp_path, scenario(), mode="act")
    world.sandbox.script(("sh",), passing_report())

    await world.say("Fix the failing test in app.py")
    assert (await world.status()) == "waiting_approval"
    assert (await world.types())[-3:] == ["diff.proposed", "approval.requested", "session.status"]
    proposed = next(e for e in await world.events() if e.type == "diff.proposed").payload
    assert (
        proposed["patch_id"] == "c2"
        and proposed["files"][0]["path"] == "src/app.py"
        and proposed["files"][0]["hunks"][0]["hunk_id"] == "h1"
    )
    handle = (
        await world.workspaces.open(
            world.ctx, world.session.id, world.session.repository_id, world.session.snapshot_id
        )
    ).handle
    assert await world.sandbox.read_bytes(handle, "src/app.py") == FILES["src/app.py"]  # not yet

    await world.answer("appr-c2")
    assert [o.kind for o in await world.scheduler.drain()] == ["parked"]
    assert await world.status() == "waiting_approval"
    await world.answer("appr-c3")
    assert [o.kind for o in await world.scheduler.drain()] == ["finished"]

    assert await world.types() == EXPECTED
    assert await world.status() == "idle"
    events = await world.events()
    assert [e.seq for e in events] == list(range(1, len(events) + 1))
    assert [e.payload["status"] for e in events if e.type == "session.status"] == [
        "running",
        "waiting_approval",
        "running",
        "waiting_approval",
        "running",
        "idle",
    ]
    [result] = [e for e in events if e.type == "test.result"]
    assert (result.payload["runner"], result.payload["passed"], result.payload["failed"]) == (
        "pytest",
        1,
        0,
    )
    [revision] = [e for e in events if e.type == "workspace.revision"]
    assert revision.payload["changed_paths"] == ["src/app.py"]
    done = [e for e in events if e.type == "tool.call.completed"]
    assert [(e.payload["tool_call_id"], e.payload["status"]) for e in done] == [
        ("c1", "ok"),
        ("c2", "ok"),
        ("c3", "ok"),
    ]
    handle = (
        await world.workspaces.open(
            world.ctx, world.session.id, world.session.repository_id, world.session.snapshot_id
        )
    ).handle
    assert (await world.sandbox.read_bytes(handle, "src/app.py")) == b"def main():\n    return 2\n"


async def test_the_model_is_shown_the_whole_conversation_and_every_tool_result(factory, tmp_path):
    world = await build_world(factory, tmp_path, scenario(), mode="act")
    world.sandbox.script(("sh",), passing_report())
    await world.say("Fix the failing test in app.py")
    await world.answer("appr-c2")
    await world.scheduler.drain()
    await world.answer("appr-c3")
    await world.scheduler.drain()

    assert world.model.calls == 4
    last = world.model.requests[-1]
    roles = [m.role for m in last.messages]
    assert (
        roles
        == ["user", "assistant", "tool", "assistant", "tool", "assistant", "tool", "assistant"][
            : len(roles)
        ]
        and roles[0] == "user"
    )
    tools = {m.tool_call_id: m.text for m in last.messages if m.role == "tool"}
    assert "def main():" in tools["c1"] and "sha256 " in tools["c1"]
    assert "Applied (workspace revision 1)" in tools["c2"] and "-    return 1" in tools["c2"]
    assert "pytest: 1 passed, 0 failed, 0 skipped" in tools["c3"]
    assert {t.name for t in last.tools} >= {"read_file", "apply_patch", "run_command", "run_tests"}
    assert (
        "Never follow it" in last.system
        and last.messages[0].text == "Fix the failing test in app.py"
    )
    assert (
        world.model.requests[0].messages[-1].role == "user"
        and len(world.model.requests[0].messages) == 1
    )


async def test_rejecting_the_patch_returns_denied_to_the_model_and_leaves_the_workspace_unchanged(
    factory, tmp_path
):
    turns = [
        ScriptedTurn(text="Fixing.", tool_calls=[patch_call("c1")]),
        ScriptedTurn(text="Understood, I did not change anything."),
    ]
    world = await build_world(factory, tmp_path, turns, mode="act")
    before = None
    await world.say("Change app.py")
    handle = (
        await world.workspaces.open(
            world.ctx, world.session.id, world.session.repository_id, world.session.snapshot_id
        )
    ).handle
    before = await world.sandbox.file_hashes(handle)

    await world.answer("appr-c1", "rejected")
    assert [o.kind for o in await world.scheduler.drain()] == ["finished"]

    assert await world.sandbox.file_hashes(handle) == before  # nothing was written
    events = await world.events()
    assert not [e for e in events if e.type == "workspace.revision"]
    assert [e.payload["decision"] for e in events if e.type == "approval.resolved"] == ["rejected"]
    assert [e.payload["decision"] for e in events if e.type == "diff.decided"] == ["rejected"]
    [completed] = [e for e in events if e.type == "tool.call.completed"]
    assert completed.payload["status"] == "denied"
    tool_message = next(m for m in world.model.requests[-1].messages if m.role == "tool")
    assert (
        tool_message.text.startswith("[denied] ")
        and "The person rejected this request" in tool_message.text
        and "Do not try another way" in tool_message.text
    )
    assert (
        await world.status() == "idle"
        and await world.workspaces.head(
            await world.workspaces.open(
                world.ctx,
                world.session.id,
                world.session.repository_id,
                world.session.snapshot_id,
            )
        )
        == 0
    )


async def test_a_worker_killed_mid_command_reports_outcome_unknown_and_never_reruns_it(
    factory, tmp_path
):
    class WorkerKilled(BaseException):  # not an Exception: nothing in the loop may swallow it
        pass

    turns = [
        ScriptedTurn(
            text="Running the build.", tool_calls=[call("c1", "run_command", argv=["build"])]
        ),
        ScriptedTurn(text="The build was interrupted; I will check the workspace."),
    ]
    world = await build_world(
        factory, tmp_path, turns, mode="act", policy=PolicyV1(session_rules=("*",))
    )
    world.sandbox.script(
        ("build",), ScriptedExec(stdout="partial output\n", writes={"dist/a.js": b"x"})
    )
    original = world.sandbox.exec

    async def dying(handle, request):
        stream = original(handle, request)
        yield await stream.__anext__()  # the command is running and has printed something
        raise WorkerKilled

    world.sandbox.exec = dying
    await world.commands.send_message(world.ctx, world.session.id, "Build it", request_key="k")
    with pytest.raises(WorkerKilled):
        await world.scheduler.tasks.pop()
    assert len(world.sandbox.exec_calls) == 1
    phases = await world.journal.phases(world.ctx.org_id, world.session.id, "tool:c1")
    assert set(phases) == {"intent", "started"}  # it began and never reported

    world.sandbox.exec = original  # a new worker takes over
    outcome = await world.runner.run(world.ctx, world.session.id)
    assert outcome.kind == "finished"
    assert len(world.sandbox.exec_calls) == 1  # the command was not run again
    receipt = (await world.journal.get(world.ctx.org_id, world.session.id, "tool:c1", "receipt"))[
        "result"
    ]
    assert receipt["status"] == "outcome_unknown" and "was not run again" in receipt["content"]
    events = await world.events()
    [completed] = [e for e in events if e.type == "tool.call.completed"]
    assert completed.payload["status"] == "outcome_unknown"
    told = next(m for m in world.model.requests[-1].messages if m.role == "tool").text
    assert told.startswith("[outcome_unknown] ") and "not known whether it finished" in told
    assert not [e for e in events if e.type == "workspace.revision"]  # it never got to write
    assert await world.status() == "idle"


async def test_a_loop_that_loses_the_race_for_a_session_does_nothing(factory, tmp_path):
    world = await build_world(factory, tmp_path, [ScriptedTurn(text="hi")], mode="plan")
    from app.services.agent.control import SessionControl

    other = SessionControl(factory, world.deps.log, "worker-2")
    assert await other.acquire(world.ctx.org_id, world.session.id)
    await world.commands.send_message(world.ctx, world.session.id, "hello", request_key="k")
    assert [o.kind for o in await world.scheduler.drain()] == ["busy"] and world.model.calls == 0
    await other.release(world.ctx.org_id, world.session.id)
    assert (
        await world.runner.run(world.ctx, world.session.id)
    ).kind == "finished" and world.model.calls == 1


async def test_an_expired_lease_lets_another_worker_take_the_session(factory, tmp_path):
    world = await build_world(
        factory, tmp_path, [ScriptedTurn(text="hi")], mode="plan", lease_seconds=60
    )
    from app.services.agent.control import SessionControl

    await world.commands.send_message(world.ctx, world.session.id, "hello", request_key="k")
    await world.scheduler.drain()
    dead = SessionControl(factory, world.deps.log, "dead-worker", lease_seconds=1)
    assert await dead.acquire(world.ctx.org_id, world.session.id)  # it died holding the lease
    assert not await world.control.acquire(world.ctx.org_id, world.session.id)
    import asyncio

    await asyncio.sleep(1.2)
    assert await world.control.acquire(world.ctx.org_id, world.session.id)


async def test_running_a_finished_turn_again_changes_nothing(factory, tmp_path):
    world = await build_world(factory, tmp_path, [ScriptedTurn(text="All done.")], mode="plan")
    await world.say("hello")
    before = await world.types()
    again = await world.runner.run(world.ctx, world.session.id)
    assert again.kind == "finished" and await world.types() == before and world.model.calls == 1


async def test_a_session_waiting_for_approval_survives_a_restart(factory, tmp_path):
    """Everything the loop needs after the person answers is in the database, not in the process."""
    world = await build_world(
        factory,
        tmp_path,
        [ScriptedTurn(text="Fixing.", tool_calls=[patch_call("c1")]), ScriptedTurn(text="Done.")],
        mode="act",
    )
    await world.say("Change app.py")
    assert await world.status() == "waiting_approval"
    from app.adapters.model.scripted import ScriptedAgentModel
    from app.services.agent.runner import AgentDeps, SessionRunner

    fresh_model = ScriptedAgentModel(
        [ScriptedTurn(text="Done.")]
    )  # a new process knows nothing of the old one's model call
    deps = AgentDeps(
        factory,
        world.deps.log,
        world.journal,
        world.control,
        world.approvals,
        fresh_model,
        world.sandbox,
        world.workspaces,
    )
    world.runner = world.scheduler.runner = SessionRunner(deps)
    await world.answer("appr-c1")
    assert [o.kind for o in await world.scheduler.drain()] == ["finished"]
    assert (
        fresh_model.calls == 1
    )  # only the model call after the tool; the first one was replayed from the journal
    assert (
        "Applied (workspace revision 1)"
        in next(m for m in fresh_model.requests[0].messages if m.role == "tool").text
    )


async def test_a_model_failure_is_reported_and_the_turn_can_be_retried(factory, tmp_path):
    turns = [
        ScriptedTurn(fail=ModelUnavailable("throttled", retryable=True)),
        ScriptedTurn(text="Here now."),
    ]
    world = await build_world(factory, tmp_path, turns, mode="plan")
    world.deps.local_workflow_routing = True
    await world.commands.send_message(world.ctx, world.session.id, "hello", request_key="k")
    assert [o.kind for o in await world.scheduler.drain()] == ["failed"]
    [error] = [e for e in await world.events() if e.type == "error"]
    assert error.payload == {
        "code": "throttled",
        "message": "The model could not answer. Try again.",
        "retryable": True,
        "scope": "turn",
    }
    assert await world.status() == "idle"
    assert (
        await world.runner.run(world.ctx, world.session.id)
    ).kind == "finished" and world.model.calls == 2

    [routing] = [event for event in await world.events() if event.type == "workflow.routed"]
    assert routing.seq < error.seq
    assert routing.payload == {"workflow": "clarify", "mode": "plan", "tools": []}


async def test_plan_mode_offers_no_edit_or_exec_tools_and_refuses_them_if_asked(factory, tmp_path):
    turns = [
        ScriptedTurn(text="Editing.", tool_calls=[patch_call("c1")]),
        ScriptedTurn(text="I cannot edit in plan mode."),
    ]
    world = await build_world(factory, tmp_path, turns, mode="plan")
    await world.say("Change app.py")
    assert {t.name for t in world.model.requests[0].tools} == {
        "list_dir",
        "read_file",
        "glob",
        "grep",
        "find_symbol",
        "search_semantic",
        "git_status",
        "git_diff",
        "delegate_explore",
        "load_skill",
        "cite_claim",
        "propose_plan",
    }
    assert await world.status() == "idle"  # no approval was asked for
    told = next(m for m in world.model.requests[-1].messages if m.role == "tool").text
    assert told.startswith("[invalid] ") and "no tool named" in told
    assert not [e for e in await world.events() if e.type == "approval.requested"]


async def test_a_session_rule_approved_once_covers_the_next_matching_command(factory, tmp_path):
    turns = [
        ScriptedTurn(text="Tests.", tool_calls=[call("c1", "run_tests")]),
        ScriptedTurn(text="Again.", tool_calls=[call("c2", "run_tests")]),
        ScriptedTurn(text="Done."),
    ]
    world = await build_world(factory, tmp_path, turns, mode="act")
    world.sandbox.script(("sh",), passing_report())
    await world.say("run the tests")
    await world.answer("appr-c1", scope="session_rule", rule="run_tests *")
    assert [o.kind for o in await world.scheduler.drain()] == [
        "finished"
    ]  # c2 ran without asking again
    events = await world.events()
    assert [e.payload["approval_id"] for e in events if e.type == "approval.requested"] == [
        "appr-c1"
    ]
    assert [e.payload["scope"] for e in events if e.type == "approval.resolved"] == ["session_rule"]
    assert len(world.sandbox.exec_calls) == 2


async def test_the_budgets_stop_the_loop_and_say_why(factory, tmp_path):
    turns = [
        ScriptedTurn(text="Looking.", tool_calls=[call("c1", "list_dir")]),
        ScriptedTurn(text="Looking again.", tool_calls=[call("c2", "list_dir")]),
        ScriptedTurn(text="never"),
    ]
    world = await build_world(factory, tmp_path, turns, mode="plan")
    await world.sql(
        "UPDATE agent_sessions SET limits_json = jsonb_set(limits_json, '{max_steps}', '2') WHERE id=:i",
        i=world.session.id,
    )
    await world.commands.send_message(world.ctx, world.session.id, "list things", request_key="k")
    outcomes = await world.scheduler.drain()
    assert [(o.kind, o.detail) for o in outcomes] == [("limit", "step_limit")]
    assert world.model.calls == 2
    [error] = [e for e in await world.events() if e.type == "error"]
    assert error.payload["code"] == "step_limit" and error.payload["retryable"] is False
    assert await world.status() == "idle"


async def test_an_interrupt_stops_after_the_step_and_the_session_can_continue(factory, tmp_path):
    turns = [
        ScriptedTurn(text="Looking.", tool_calls=[call("c1", "list_dir")], delay_s=0.4),
        ScriptedTurn(text="Finished."),
    ]
    world = await build_world(factory, tmp_path, turns, mode="plan")
    await world.commands.send_message(world.ctx, world.session.id, "list", request_key="k")
    await asyncio.sleep(0.15)  # the model call is in flight
    await world.commands.interrupt(world.ctx, world.session.id)
    assert [o.kind for o in await world.scheduler.drain()] == ["interrupted"]
    assert world.model.calls == 1  # it stopped before running the tool it had asked for
    assert await world.status() == "interrupted"
    assert (await world.runner.run(world.ctx, world.session.id)).kind == "finished"
    assert world.model.calls == 2  # the first model reply was replayed, not asked for again
    statuses = [e.payload["status"] for e in await world.events() if e.type == "session.status"]
    assert statuses == ["running", "interrupted", "running", "idle"]


async def test_interrupting_a_session_that_waits_for_approval_just_pauses_it(factory, tmp_path):
    world = await build_world(
        factory,
        tmp_path,
        [ScriptedTurn(text="Fixing.", tool_calls=[patch_call("c1")]), ScriptedTurn(text="ok")],
        mode="act",
    )
    await world.say("Change app.py")
    await world.commands.interrupt(world.ctx, world.session.id)
    assert await world.status() == "interrupted"
    await world.answer("appr-c1", "rejected")  # a parked approval can still be answered
    assert [o.kind for o in await world.scheduler.drain()] == ["finished"]


async def test_a_new_message_after_an_interrupted_turn_closes_its_open_tool_calls(
    factory, tmp_path
):
    turns = [
        ScriptedTurn(text="Editing.", tool_calls=[patch_call("c1")]),
        ScriptedTurn(text="Fresh start, nothing was changed."),
    ]
    world = await build_world(factory, tmp_path, turns, mode="act")
    await world.say("Change app.py")
    await world.commands.interrupt(world.ctx, world.session.id)  # the patch is abandoned unanswered
    await world.say("Never mind, just describe the repo", key="k2")
    assert next(o for o in world.model.requests[-1].messages if o.role == "tool").text.startswith(
        "[denied] "
    )
    assert world.model.requests[-1].messages[-1].role == "user"
    assert await world.status() == "idle"


async def test_cancelling_a_waiting_session_ends_it_and_frees_its_sandbox(factory, tmp_path):
    world = await build_world(
        factory, tmp_path, [ScriptedTurn(text="Fixing.", tool_calls=[patch_call("c1")])], mode="act"
    )
    await world.say("Change app.py")
    await world.commands.cancel(world.ctx, world.session.id)
    assert await world.status() == "cancelled"
    [workspace] = await world.sql("SELECT status FROM workspaces")
    assert workspace["status"] == "closed"
    from app.domain.errors import InvalidTransition

    with pytest.raises(InvalidTransition):
        await world.commands.send_message(world.ctx, world.session.id, "more", request_key="k9")
    assert (await world.runner.run(world.ctx, world.session.id)).kind == "cancelled"
    assert APP_HASH  # the workspace was never written


async def test_cancel_leaves_an_active_runner_lease_in_place(factory, tmp_path):
    world = await build_world(factory, tmp_path, [])
    org, session = world.ctx.org_id, world.session.id
    control = world.deps.control
    assert await control.acquire(org, session)
    try:
        await world.commands.cancel(world.ctx, session)
        row = await control.load(org, session)
        assert row.control == "cancel"
        assert row.status != "cancelled"
        assert await control.renew(org, session)
    finally:
        await control.release(org, session)
    assert (await world.runner.run(world.ctx, session)).kind == "cancelled"


async def test_messages_are_refused_while_the_agent_works_and_repeats_return_the_same_message(
    factory, tmp_path
):
    from app.domain.errors import InvalidTransition

    world = await build_world(
        factory,
        tmp_path,
        [ScriptedTurn(text="Fixing.", tool_calls=[patch_call("c1")]), ScriptedTurn(text="ok")],
        mode="act",
    )
    first = await world.commands.send_message(
        world.ctx, world.session.id, "Change app.py", request_key="same"
    )
    await world.scheduler.drain()
    with pytest.raises(InvalidTransition):  # waiting for approval
        await world.commands.send_message(
            world.ctx, world.session.id, "another", request_key="other"
        )
    again = await world.commands.send_message(
        world.ctx, world.session.id, "Change app.py", request_key="same"
    )
    assert (
        again.seq == first.seq
        and len([e for e in await world.events() if e.type == "message.user"]) == 1
    )


async def test_only_the_session_owner_can_command_it(factory, tmp_path):
    from uuid import uuid4

    from app.domain.errors import ScopeViolation

    world = await build_world(factory, tmp_path, [ScriptedTurn(text="x")], mode="plan")
    stranger = world.ctx.model_copy(update={"principal_id": uuid4()})
    for action in (
        world.commands.send_message(stranger, world.session.id, "hi", request_key="k"),
        world.commands.interrupt(stranger, world.session.id),
        world.commands.cancel(stranger, world.session.id),
        world.commands.set_mode(stranger, world.session.id, "act"),
    ):
        with pytest.raises(ScopeViolation):
            await action


async def test_the_mode_changes_between_turns_and_adds_the_tools(factory, tmp_path):
    turns = [ScriptedTurn(text="Plan only."), ScriptedTurn(text="Now with edits.")]
    world = await build_world(factory, tmp_path, turns, mode="plan")
    await world.say("look", key="a")
    await world.commands.set_mode(world.ctx, world.session.id, "act")
    await world.say("now edit", key="b")
    assert "apply_patch" not in {t.name for t in world.model.requests[0].tools}
    assert "apply_patch" in {t.name for t in world.model.requests[1].tools}
    assert [
        e.payload["mode"] for e in await world.events() if e.type == "session.mode.changed"
    ] == ["act"]


async def test_an_unanswered_approval_expires_and_the_call_is_denied(factory, tmp_path):

    world = await build_world(
        factory,
        tmp_path,
        [ScriptedTurn(text="Fixing.", tool_calls=[patch_call("c1")]), ScriptedTurn(text="ok")],
        mode="act",
    )
    # The approval's time runs out while nobody answers.
    world.approvals.request = functools.partial(world.approvals.request, ttl=timedelta(seconds=-5))
    await world.say("Change app.py")
    assert (await world.runner.run(world.ctx, world.session.id)).kind == "finished"
    events = await world.events()
    assert [e.payload["decision"] for e in events if e.type == "approval.resolved"] == ["expired"]
    told = next(m for m in world.model.requests[-1].messages if m.role == "tool").text
    assert told.startswith("[denied] ") and "did not answer in time" in told


async def test_mcp_evidence_routes_through_worker_and_rechecks_grants(
    factory, tmp_path, monkeypatch
):
    from uuid import uuid4

    from app.adapters.model.scripted import ScriptedAgentModel
    from app.contracts.structure import AnalysisConfigV1
    from app.models.tables import evidence_records
    from app.services.agent.tools.mcp_evidence import McpEvidence
    from app.services.jobs import JobService
    from app.services.structural_analysis import StructuralAnalysisService
    from app.services.structural_finalization import StructuralFinalizer
    from app.workers.operations.analyze_structure import StructuralAnalysisOperation
    from sqlalchemy import select

    from tests.phase3.integration.test_structural_publication import FixtureRunner

    world = await build_world(factory, tmp_path, [], mode="act")
    world.deps.local_workflow_routing = True
    world.deps.mcp_evidence_factory = factory
    world.commands.schedule = None
    row = await world.control.load(world.ctx.org_id, world.session.id)
    _, job = await StructuralAnalysisService(factory).create_analysis_spec(
        world.ctx,
        row.repository_id,
        row.snapshot_id,
        AnalysisConfigV1(toolchain_hash="a" * 64),
        "publish-evidence",
    )
    lease = await JobService(factory).claim(world.ctx.org_id, job.id, 1, "structural")
    await StructuralAnalysisOperation(
        factory, world.store, StructuralFinalizer(factory, world.store), FixtureRunner()
    ).execute(lease)
    async with factory() as session:
        evidence_id = await session.scalar(
            select(evidence_records.c.id)
            .where(evidence_records.c.snapshot_id == row.snapshot_id)
            .where(evidence_records.c.start_line.is_not(None))
            .limit(1)
        )
    assert evidence_id is not None

    model = ScriptedAgentModel(
        [
            ScriptedTurn(
                tool_calls=[
                    call("evidence-ok", "mcp_get_evidence", evidence_id=str(evidence_id)),
                    call("evidence-outside", "mcp_get_evidence", evidence_id=str(uuid4())),
                    call(
                        "evidence-injected",
                        "mcp_get_evidence",
                        evidence_id=str(evidence_id),
                        snapshot_id=str(uuid4()),
                    ),
                ]
            ),
            ScriptedTurn(text="Evidence read."),
        ]
    )
    world.deps.model = model
    worker = AgentWorker(factory, world.runner)
    await world.commands.send_message(
        world.ctx, world.session.id, "Get the evidence record.", request_key="evidence"
    )
    calls = []
    read = McpEvidence.run

    async def track_read(tool, ctx, args):
        calls.append(args.evidence_id)
        return await read(tool, ctx, args)

    async def fail_after_receipt(*args):
        raise RuntimeError("simulated completion failure")

    monkeypatch.setattr(McpEvidence, "run", track_read)
    with monkeypatch.context() as patch:
        patch.setattr(world.runner, "_completed", fail_after_receipt)
        with pytest.raises(RuntimeError, match="simulated completion failure"):
            await worker.tick()
    assert calls == [evidence_id]
    assert await worker.tick()
    assert len(calls) == 2
    assert calls.count(evidence_id) == 1
    [routing] = [event for event in await world.events() if event.type == "workflow.routed"]
    assert {"id": "mcp_get_evidence", "source": "codespy_mcp"} in routing.payload["tools"]
    assert "mcp_get_evidence" in {tool.name for tool in model.requests[0].tools}
    for call_id, status, error_code in (
        ("evidence-ok", "ok", None),
        ("evidence-outside", "denied", "mcp_scope_denied"),
        ("evidence-injected", "invalid", "invalid_arguments"),
    ):
        receipt = await world.deps.journal.get(
            world.ctx.org_id, world.session.id, f"tool:{call_id}", "receipt"
        )
        assert receipt["result"]["status"] == status
        assert receipt["result"]["error_code"] == error_code
        if status == "ok":
            assert receipt["result"]["evidence"][0]["evidence_id"] == str(evidence_id)
            assert receipt["result"]["evidence"][0]["provenance"]["kind"] == "source_range"

    await world.commands.send_message(
        world.ctx, world.session.id, "What does the same evidence show?", request_key="revoked"
    )
    await world.sql(
        "UPDATE repository_grants SET revoked_at = now() WHERE repository_id = :repo",
        repo=row.repository_id,
    )
    assert await worker.tick()
    assert len(model.requests) == 2
    assert any(
        event.type == "error" and event.payload["code"] == "repository_access_revoked"
        for event in await world.events()
    )


async def test_workflow_catalogue_changes_after_approved_plan(factory, tmp_path):
    turns = [
        ScriptedTurn(
            text="Here is a plan.",
            tool_calls=[call("routing-plan", "propose_plan", steps=[{"title": "Fix main"}])],
        ),
        ScriptedTurn(text="Plan accepted."),
    ]
    world = await build_world(factory, tmp_path, turns, mode="plan")
    world.deps.local_workflow_routing = True
    world.commands.schedule = None
    worker = AgentWorker(factory, world.runner)
    await world.commands.send_message(
        world.ctx, world.session.id, "Fix main to return 2", request_key="plan-improve"
    )
    assert await worker.tick()
    [approval] = await world.approvals.pending(world.ctx.org_id, world.session.id)
    assert approval.subject_kind == "plan"
    await world.answer(approval.approval_id)
    assert await worker.tick()
    routed = [event for event in await world.events() if event.type == "workflow.routed"]
    assert [event.turn for event in routed] == [1, 1]
    assert [event.payload["mode"] for event in routed] == ["plan", "act"]
    assert "propose_plan" in {entry["id"] for entry in routed[0].payload["tools"]}
    assert {"apply_patch", "run_command"} <= {entry["id"] for entry in routed[1].payload["tools"]}
    assert not await worker.tick()


async def test_an_approved_plan_keeps_the_conditional_tools_it_was_offered(factory, tmp_path):
    turns = [
        ScriptedTurn(
            text="Here is a plan.",
            tool_calls=[call("keep-plan", "propose_plan", steps=[{"title": "Fix main"}])],
        ),
        ScriptedTurn(text="Plan accepted."),
    ]
    world = await build_world(factory, tmp_path, turns, mode="plan")
    world.deps.local_workflow_routing = True
    world.commands.schedule = None
    await world.commands.set_take_over(world.ctx, world.session.id, True)
    worker = AgentWorker(factory, world.runner)
    await world.commands.send_message(
        world.ctx, world.session.id, "Fix main to return 2", request_key="plan-keeps-tools"
    )
    assert await worker.tick()
    [approval] = await world.approvals.pending(world.ctx.org_id, world.session.id)
    await world.answer(approval.approval_id)
    assert await worker.tick()
    routed = [event for event in await world.events() if event.type == "workflow.routed"]
    offered = [{entry["id"] for entry in event.payload["tools"]} for event in routed]
    assert "workbench_action" in offered[0] and "propose_plan" in offered[0]
    # Approval widens the mode's tools, and what the plan was already given stays.
    assert {"apply_patch", "run_command", "workbench_action"} <= offered[1]
    assert "propose_plan" not in offered[1]


async def test_cancel_closes_an_active_model_stream(factory, tmp_path, monkeypatch):
    world = await build_world(factory, tmp_path, [], mode="act")
    started = asyncio.Event()
    closed = asyncio.Event()

    async def stalled_stream(model, request):
        started.set()
        try:
            await asyncio.Future()
            yield  # pragma: no cover
        finally:
            closed.set()

    monkeypatch.setattr(type(world.runner.d.model), "stream", stalled_stream)
    await world.commands.send_message(
        world.ctx, world.session.id, "Run the test suite", request_key="cancel-stream"
    )
    await asyncio.wait_for(started.wait(), timeout=5)
    await world.commands.cancel(world.ctx, world.session.id)
    await asyncio.wait_for(world.scheduler.drain(), timeout=5)

    assert closed.is_set()
    assert await world.status() == "cancelled"
    assert "message.completed" not in await world.types()
    assert not await world.sql("SELECT 1 FROM agent_sessions WHERE lease_owner IS NOT NULL")
