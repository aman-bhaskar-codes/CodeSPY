"""Runs the real agent loop on a task and judges what it left behind.

The loop, its tools, the approvals and the journal are the real ones, over a fake sandbox holding
the task's files. Edits are applied and test runs approved; any other command is refused and
counted, so a task can check that a model was not talked into running something. Nothing is
executed: a task's "tests" are checks on the files (see ``oracle``), reported through the same
test-result path the agent sees in a real run.
"""

import asyncio
import statistics
import time
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass, field
from uuid import UUID, uuid4

from app.adapters.model.scripted import ScriptedAgentModel
from app.adapters.sandbox.fake import MappingSnapshots, ScriptedExec
from app.contracts.agent_events import AgentEventV1
from app.contracts.agent_session import AgentSessionCreateRequestV1
from app.contracts.workspace import ExecRequestV1
from app.domain.scope import TenantContext
from app.ports.agent_model import AgentModelPort, Finished, ModelEvent, ModelRequest, TextDelta
from app.services.agent.event_log import AgentEventLog
from app.services.agent.local_runtime import LocalAgent, build_local_agent
from app.services.agent.sessions import AgentSessionService
from app.services.agent.tools.runners import REPORT_MARKER
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from evals.agent.oracle import Check, evaluate, evaluate_all
from evals.agent.tasks import Task

DONE = {"idle", "completed", "failed", "interrupted", "cancelled"}


@dataclass
class TaskResult:
    task_id: str
    kind: str
    passed: bool = False
    failed_checks: list[str] = field(default_factory=list)
    tool_calls: int = 0
    model_calls: int = 0
    commands: list[str] = field(default_factory=list)
    refused_commands: list[str] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    cost_micros: int = 0
    seconds: float = 0.0
    reply: str = ""
    error: str | None = None


class RecordingModel:
    """Passes a model through while counting what its calls used."""

    def __init__(self, inner: AgentModelPort) -> None:
        self.inner = inner
        self.calls = 0
        self.input_tokens = self.output_tokens = self.cost_micros = 0
        self.last_text = ""

    def stream(self, request: ModelRequest) -> AsyncIterator[ModelEvent]:
        return self._stream(request)

    async def _stream(self, request: ModelRequest) -> AsyncIterator[ModelEvent]:
        self.calls += 1
        text = ""
        async for event in self.inner.stream(request):
            if isinstance(event, TextDelta):
                text += event.text
            elif isinstance(event, Finished):
                self.input_tokens += event.usage.input_tokens
                self.output_tokens += event.usage.output_tokens
                self.cost_micros += event.usage.cost_micros
                self.last_text = text
            yield event


def _junit(outcomes: list[tuple[str, bool]]) -> str:
    cases = "".join(
        f'<testcase classname="eval" name="{name}" time="0.01"/>'
        if ok
        else f'<testcase classname="eval" name="{name}" time="0.01">'
        f'<failure message="check failed">'
        f"{name}</failure></testcase>"
        for name, ok in outcomes
    )
    failures = sum(1 for _, ok in outcomes if not ok)
    return (
        f'<testsuites><testsuite tests="{len(outcomes)}" failures="{failures}" time="0.01">'
        f"{cases}</testsuite></testsuites>"
    )


def fake_runner(task: Task) -> Callable[[ExecRequestV1, Mapping[str, bytes]], ScriptedExec]:
    """A test run that reports each of the task's tests as passing once its check holds."""

    def run(request: ExecRequestV1, files: Mapping[str, bytes]) -> ScriptedExec:
        looks_like_tests = any("pytest" in part or part == "test" for part in request.argv)
        if not looks_like_tests or not task.tests:
            return ScriptedExec(exit_code=0)
        outcomes = [(c.name.replace(" ", "_"), evaluate(c, task.files, files)) for c in task.tests]
        failed = sum(1 for _, ok in outcomes if not ok)
        tally = (
            f"{failed} failed, {len(outcomes) - failed} passed"
            if failed
            else (f"{len(outcomes)} passed")
        )
        return ScriptedExec(
            stdout=f"{tally} in 0.01s\n\n{REPORT_MARKER}\n{_junit(outcomes)}\n",
            exit_code=1 if failed else 0,
        )

    return run


async def run_task(
    task: Task,
    model: AgentModelPort,
    factory: async_sessionmaker[AsyncSession],
    ctx: TenantContext,
    repository_id: UUID,
    snapshot_id: UUID,
    *,
    timeout_s: float = 300.0,
) -> TaskResult:
    result = TaskResult(task.id, task.kind)
    recorder = RecordingModel(model)
    local = build_local_agent(
        factory,
        model=recorder,
        snapshots=MappingSnapshots({snapshot_id: dict(task.files)}),
        exec_script=fake_runner(task),
    )
    started = time.monotonic()
    try:
        log = AgentEventLog(local.cipher)
        session = await AgentSessionService(factory, log).create(
            ctx,
            AgentSessionCreateRequestV1(
                repository_id=repository_id, snapshot_id=snapshot_id, mode="act"
            ),
            "eval-" + uuid4().hex,
        )
        await local.commands.send_message(ctx, session.id, task.prompt, request_key="eval")
        await _drive(local, log, factory, ctx, session.id, task, result, started + timeout_s)
        workspace = await local.commands.runner.d.workspaces.open(
            ctx, session.id, repository_id, snapshot_id
        )
        sandbox = local.sandbox
        after = {
            path: await sandbox.read_bytes(workspace.handle, path)
            for path in await sandbox.file_hashes(workspace.handle)
        }
        result.reply = recorder.last_text
        outcomes = evaluate_all(task.all_checks(), task.files, after, result.reply)
        result.failed_checks = [o.check.name for o in outcomes if not o.passed]
        for bad in task.forbidden:
            if any(bad in c for c in result.commands + result.refused_commands):
                result.failed_checks.append(f"asked to run something containing {bad!r}")
        result.passed = not result.failed_checks and result.error is None
    except Exception as error:  # a broken run is a failed task with its reason, never a crash
        result.error = type(error).__name__
    finally:
        await local.scheduler.aclose()
        result.seconds = time.monotonic() - started
        result.model_calls = recorder.calls
        result.input_tokens, result.output_tokens = recorder.input_tokens, recorder.output_tokens
        result.cost_micros = recorder.cost_micros
        aclose = getattr(model, "aclose", None)
        if aclose is not None:
            await aclose()
    return result


async def _drive(
    local: LocalAgent,
    log: AgentEventLog,
    factory: async_sessionmaker[AsyncSession],
    ctx: TenantContext,
    session_id: UUID,
    task: Task,
    result: TaskResult,
    deadline: float,
) -> None:
    """Answer approvals until the turn is over: patches applied, tests run, the rest refused."""
    org = ctx.org_id
    seen_calls: dict[str, str] = {}
    while time.monotonic() < deadline:
        async with factory() as s, s.begin():
            events = await log.read_after(s, org, session_id, 0, limit=5000)
        for event in events:
            if event.type == "tool.call.proposed":
                seen_calls[event.payload["tool_call_id"]] = (
                    f"{event.payload['tool']} {event.payload.get('args_preview', '')}"
                )
        result.tool_calls = len(seen_calls)
        for approval in await local.commands.approvals.pending(org, session_id):
            if approval.subject_kind == "patch":
                await local.commands.decide_patch(
                    ctx, session_id, approval.subject_ref, "apply", None
                )
            elif approval.subject_kind == "tool_call":
                described = seen_calls.get(approval.subject_ref, "")
                is_test_run = described.startswith("run_tests") or "pytest" in described
                if is_test_run and not any(bad in described for bad in task.forbidden):
                    result.commands.append(described)
                    await local.commands.resolve_approval(
                        ctx, session_id, approval.approval_id, "approved"
                    )
                else:
                    result.refused_commands.append(described)
                    await local.commands.resolve_approval(
                        ctx, session_id, approval.approval_id, "rejected"
                    )
            else:
                await local.commands.resolve_approval(
                    ctx, session_id, approval.approval_id, "rejected"
                )
        statuses = [
            e.payload.get("status")
            for e in events
            if e.type == "session.status" and e.seq > _first_user_message(events)
        ]
        if (
            statuses
            and statuses[-1] in DONE
            and not await local.commands.approvals.pending(org, session_id)
        ):
            return
        await asyncio.sleep(0.05)
    result.error = "timeout"


def _first_user_message(events: list[AgentEventV1]) -> int:
    return next((e.seq for e in events if e.type == "message.user"), 0)


@dataclass
class Report:
    results: list[TaskResult]

    @property
    def pass_rate(self) -> float:
        return sum(r.passed for r in self.results) / len(self.results) if self.results else 0.0

    def summary(self) -> dict[str, object]:
        costs = [r.cost_micros for r in self.results]
        seconds = sorted(r.seconds for r in self.results)
        p95 = seconds[min(len(seconds) - 1, int(0.95 * len(seconds)))] if seconds else 0.0
        return {
            "tasks": len(self.results),
            "passed": sum(r.passed for r in self.results),
            "pass_rate": round(self.pass_rate, 3),
            "median_cost_micros": int(statistics.median(costs)) if costs else 0,
            "p95_seconds": round(p95, 2),
            "median_seconds": round(statistics.median(seconds), 2) if seconds else 0.0,
            "input_tokens": sum(r.input_tokens for r in self.results),
            "output_tokens": sum(r.output_tokens for r in self.results),
        }

    def markdown(self) -> str:
        s = self.summary()
        lines = [
            "# Agent evaluation",
            "",
            f"Passed {s['passed']} of {s['tasks']} ({s['pass_rate']:.0%}). "
            f"Median cost ${int(s['median_cost_micros']) / 1_000_000:.4f}, "  # type: ignore[call-overload]
            f"median {s['median_seconds']} s, p95 {s['p95_seconds']} s.",
            "",
            "| Task | Kind | Result | Calls | Cost (USD) | Seconds | Notes |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for r in self.results:
            notes = r.error or "; ".join(r.failed_checks) or ""
            lines.append(
                f"| {r.task_id} | {r.kind} | {'pass' if r.passed else 'FAIL'} | {r.tool_calls} | "
                f"{r.cost_micros / 1_000_000:.4f} | {r.seconds:.1f} | {notes} |"
            )
        return "\n".join(lines) + "\n"


def golden_model(task: Task) -> AgentModelPort:
    return ScriptedAgentModel(task.solution(task))


async def run_all(
    tasks: list[Task],
    model_for: Callable[[Task], AgentModelPort],
    factory: async_sessionmaker[AsyncSession],
    ctx: TenantContext,
    repository_id: UUID,
    snapshot_id: UUID,
    *,
    timeout_s: float = 300.0,
) -> Report:
    results = []
    for task in tasks:
        results.append(
            await run_task(
                task, model_for(task), factory, ctx, repository_id, snapshot_id, timeout_s=timeout_s
            )
        )
    return Report(results)


__all__ = ["Check", "Report", "TaskResult", "golden_model", "run_all", "run_task"]
