# ruff: noqa: E501
"""A runnable agent for the local stack: a rule-based stand-in for the model, a demo workspace, and the wiring.

It exists so the whole agent path (HTTP commands, the loop, the journal, approvals, the event stream and
the browser) can be exercised end to end on a developer machine without a model provider or a
container runtime. The model follows a fixed script over a small demo workspace; the sandbox is the
in-memory one, and "running the tests" reports a failure until the demo's bug is fixed in the files.
It is opt-in and never part of a deployed API.
"""

import asyncio
import hashlib
import json
import logging
import os
import re
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.sandbox.browser_actions import DockerBrowserActions
from app.adapters.sandbox.devcontainer import DevContainerSandbox
from app.adapters.sandbox.fake import FakeSandbox, ScriptedExec
from app.adapters.sandbox.react_builder import DockerReactBuilder
from app.contracts.workspace import ExecRequestV1, SnapshotRefV1
from app.domain.scope import TenantContext
from app.logging_safe import describe
from app.ports.agent_model import (
    AgentModelPort,
    Finished,
    ModelEvent,
    ModelRequest,
    ModelToolCall,
    ModelUsage,
    TextDelta,
    ToolCallRequested,
)
from app.ports.sandbox import SandboxPort, SnapshotFilesPort, content_hash
from app.services.agent.approvals import ApprovalService
from app.services.agent.audit import AuditLog, KillSwitch
from app.services.agent.commands import AgentCommands
from app.services.agent.control import SessionControl, SessionRow
from app.services.agent.event_log import AgentEventLog, EventCipher
from app.services.agent.journal import AgentJournal, JournalCipher
from app.services.agent.limits import AgentLimits, Bucket, LimitService
from app.services.agent.policy import PolicyV1
from app.services.agent.runner import AgentDeps, SessionRunner
from app.services.agent.tools.runners import REPORT_MARKER
from app.services.usage import UsageRecorder
from app.services.workspace.service import WorkspaceService
from app.workers.agent_worker import AgentWorker

logger = logging.getLogger(__name__)

TEST_FILE = "backend/tests/test_auth.py"
AUTH_FILE = "backend/app/auth.py"
TOKENS_FILE = "backend/app/tokens.py"

DEMO_FILES: dict[str, bytes] = {
    "pyproject.toml": b'[tool.pytest.ini_options]\ntestpaths = ["backend/tests"]\n',
    TEST_FILE: (
        b"from backend.app.auth import is_expired, too_old\n"
        b"from backend.app.tokens import lifetime\n\n\n"
        b"def test_expiry_includes_the_boundary():\n    assert is_expired(10, 10)\n\n\n"
        b"def test_age_limit_includes_the_boundary():\n    assert too_old(5, 5)\n\n\n"
        b"def test_token_lifetime():\n    assert lifetime(3600) == 3600\n"
    ),
    AUTH_FILE: (
        b'"""Session expiry rules."""\n\n\n'
        b"def is_expired(now, exp):\n"
        b'    """A token is expired from the moment of its expiry."""\n'
        b"    if now > exp:\n"
        b"        return True\n"
        b"    return False\n\n\n"
        b"# The limits below are checked on every request.\n"
        b"# Keep them cheap: no I/O, no logging.\n"
        b"# They are part of the public behaviour of the API.\n"
        b"# Changing them needs a note in the changelog.\n"
        b"# The age is measured in whole seconds.\n"
        b"# A negative age is treated as zero by the caller.\n\n\n"
        b"def too_old(age, limit):\n"
        b"    return age > limit\n"
    ),
    TOKENS_FILE: (
        b'"""Token lifetimes."""\n\n\ndef lifetime(base):\n    ttl = base - 1\n    return ttl\n'
    ),
}


def _sha(path: str) -> str:
    return hashlib.sha256(DEMO_FILES[path]).hexdigest()


def _edit(path: str, search: str, replace: str) -> dict[str, str]:
    return {"path": path, "expected_hash": _sha(path), "search": search, "replace": replace}


def _call(call_id: str, name: str, **arguments: object) -> ToolCallRequested:
    return ToolCallRequested(ModelToolCall(call_id, name, json.dumps(arguments)))


_USAGE = ModelUsage(1200, 40, 0, 0, 4000)


class DemoAgentModel:
    """Follows one script, decided only by the conversation it is shown, so a restarted loop agrees with itself.

    Read the test and the code, propose a three-hunk patch, run the tests, and (if they still fail) propose
    the last hunk and run them again; answer in a sentence when done or when something was refused.
    """

    def stream(self, request: ModelRequest) -> AsyncIterator[ModelEvent]:
        return self._stream(request)

    async def _stream(self, request: ModelRequest) -> AsyncIterator[ModelEvent]:
        messages = request.messages
        tag = f"d{sum(1 for m in messages if m.role == 'assistant') + 1}"
        since, planned = 0, False
        for message in reversed(messages):
            if message.role == "user":
                break
            if message.role == "assistant":
                since += 1
                planned = planned or any(c.name == "propose_plan" for c in message.tool_calls)
        last = messages[-1].text if messages[-1].role == "tool" else ""
        tool_names = {tool.name for tool in request.tools}
        shows = "workbench_action" in tool_names  # the person handed the session over
        if "propose_plan" not in tool_names and "apply_patch" not in tool_names:
            if since == 0:
                text, calls = self._decide(tag, 0, last, shows)
            elif since == 1:
                # Two findings, cited. The second overreaches on purpose: the server must catch it.
                text, calls = (
                    "Citing what I found.",
                    [
                        _call(
                            f"{tag}c",
                            "cite_claim",
                            text="is_expired treats a token as expired only after its expiry",
                            path=AUTH_FILE,
                            start_line=4,
                            end_line=8,
                            quote="if now > exp:",
                        ),
                        _call(
                            f"{tag}d",
                            "cite_claim",
                            text="too_old already includes the boundary",
                            path=AUTH_FILE,
                            start_line=19,
                            end_line=20,
                            quote="age >= limit",
                        ),
                    ],
                )
            else:
                text, calls = (
                    f"The expiry and age checks are in `{AUTH_FILE}`. "
                    f"The boundary tests are in `{TEST_FILE}`. "
                    "One of my two citations did not hold: `too_old` uses `>`, not `>=`.",
                    [],
                )
        elif "propose_plan" in tool_names and since == 1:
            # Plan mode: read, then put a plan to the person instead of editing.
            text, calls = self._plan(tag)
        elif planned and last.startswith(("[denied]", "[invalid]")) and since == 2:
            text, calls = "Understood. I will not act on that plan.", []
        else:
            # An approved plan is one extra step before the usual script resumes.
            text, calls = self._decide(tag, since - (1 if planned else 0), last, shows)
        for start in range(0, len(text), 30):
            yield TextDelta(text[start : start + 30])
            await asyncio.sleep(0.02)
        for call in calls:
            yield call
        yield Finished("tool_use" if calls else "end_turn", _USAGE)

    @staticmethod
    def _plan(tag: str) -> tuple[str, list[ToolCallRequested]]:
        return (
            "Here is what I propose to do. Please approve the plan before I change anything.",
            [
                _call(
                    f"{tag}n",
                    "propose_plan",
                    steps=[
                        {
                            "title": "Change the expiry and age checks in auth.py to include the boundary"
                        },
                        {"title": "Fix the lifetime calculation in tokens.py"},
                        {"title": "Run the tests and report the result"},
                    ],
                )
            ],
        )

    @staticmethod
    def _decide(
        tag: str, since: int, last: str, shows: bool = False
    ) -> tuple[str, list[ToolCallRequested]]:
        refused = last.startswith(("[denied]", "[invalid]"))
        if since == 0:
            show = (
                [_call(f"{tag}w", "workbench_action", action="open_file", path=AUTH_FILE)]
                if shows
                else []
            )
            return (
                "I'll read the failing test and the code it covers.",
                [
                    _call(f"{tag}a", "read_file", path=TEST_FILE),
                    _call(f"{tag}b", "read_file", path=AUTH_FILE),
                    *show,
                ],
            )
        if since == 1:
            return (
                "The checks use `>` where they must use `>=`, in **three places**:\n\n- `auth.py`: the expiry check and the age check\n- `tokens.py`: the lifetime",
                [
                    _call(
                        f"{tag}p",
                        "apply_patch",
                        edits=[
                            _edit(AUTH_FILE, "    if now > exp:\n", "    if now >= exp:\n"),
                            _edit(
                                AUTH_FILE, "    return age > limit\n", "    return age >= limit\n"
                            ),
                            _edit(TOKENS_FILE, "    ttl = base - 1\n", "    ttl = base\n"),
                        ],
                    )
                ],
            )
        if since == 2:
            if refused:
                return "Understood. I changed nothing.", []
            show = [_call(f"{tag}v", "workbench_action", action="show_terminal")] if shows else []
            return "Running the tests now.", [*show, _call(f"{tag}t", "run_tests")]
        failing = re.search(r"\b[1-9]\d* failed", last) is not None
        if since == 3:
            if refused:
                return "Understood. I did not run the tests.", []
            if not failing:
                return "All the tests pass.", []
            return (
                "One test still fails: the lifetime in `tokens.py` is off by one. I'll fix that last hunk.",
                [
                    _call(
                        f"{tag}q",
                        "apply_patch",
                        edits=[_edit(TOKENS_FILE, "    ttl = base - 1\n", "    ttl = base\n")],
                    )
                ],
            )
        if since == 4:
            if refused:
                return "Understood. The remaining test still fails.", []
            return "Running the tests again.", [_call(f"{tag}u", "run_tests")]
        return (
            "Fixed. The checks now include the boundary and the tests pass."
            if not failing
            else "The tests still fail."
        ), []


def _junit(failing: bool) -> str:
    cases = (
        '<testcase classname="backend.tests.test_auth" name="test_expiry_includes_the_boundary" time="0.01"/>'
        '<testcase classname="backend.tests.test_auth" name="test_age_limit_includes_the_boundary" time="0.01"/>'
    )
    if failing:
        cases += (
            '<testcase classname="backend.tests.test_auth" name="test_token_lifetime" time="0.01">'
            '<failure message="assert 3599 == 3600">AssertionError: assert 3599 == 3600</failure></testcase>'
        )
    else:
        cases += (
            '<testcase classname="backend.tests.test_auth" name="test_token_lifetime" time="0.01"/>'
        )
    tests, failures = 3, 1 if failing else 0
    return f'<testsuites><testsuite tests="{tests}" failures="{failures}" time="0.03">{cases}</testsuite></testsuites>'


def _grep(request: ExecRequestV1, files: Mapping[str, bytes]) -> ScriptedExec:
    """The demo's stand-in for ``grep -rnIHZ [-E|-F] [-i] [-w] -e PATTERN -- .`` over the workspace files."""
    argv = request.argv
    pattern = argv[argv.index("-e") + 1] if "-e" in argv else ""
    source = pattern if "-E" in argv else re.escape(pattern)
    if "-w" in argv:
        source = rf"\b(?:{source})\b"
    try:
        compiled = re.compile(source, re.IGNORECASE if "-i" in argv else 0)
    except re.error:
        return ScriptedExec(stderr="grep: invalid regular expression\n", exit_code=2)
    lines: list[str] = []
    for path in sorted(files):
        if path.split("/", 1)[0] == ".git" or b"\x00" in files[path]:
            continue
        for number, text in enumerate(files[path].decode("utf-8", "replace").split("\n"), 1):
            if compiled.search(text):
                lines.append(f"./{path}\x00{number}:{text}\n")
    return ScriptedExec(stdout="".join(lines), exit_code=0 if lines else 1)


def _run(request: ExecRequestV1, files: Mapping[str, bytes]) -> ScriptedExec:
    """The demo's "tests": they fail while the lifetime is off by one, and pass once the files are fixed."""
    if request.argv[0] == "grep":
        return _grep(request, files)
    failing = b"base - 1" in files.get(TOKENS_FILE, b"")
    tally = "1 failed, 2 passed" if failing else "3 passed"
    return ScriptedExec(
        stdout=f"{tally} in 0.03s\n\n{REPORT_MARKER}\n{_junit(failing)}\n",
        exit_code=1 if failing else 0,
    )


class DemoSnapshots:
    """Every snapshot is the demo workspace: the local agent works on it whatever the snapshot is."""

    async def files(self, ref: SnapshotRefV1) -> AsyncIterator[tuple[str, bytes]]:
        for path, data in DEMO_FILES.items():
            yield path, data


class LocalScheduler:
    """Runs the loop in the API process, one task per wake-up, as a queue would elsewhere."""

    def __init__(self, runner: SessionRunner) -> None:
        self._runner = runner
        self._tasks: set[asyncio.Task[object]] = set()

    async def __call__(self, ctx: TenantContext, session_id: UUID) -> None:
        task = asyncio.create_task(self._runner.run(ctx, session_id))
        self._tasks.add(task)
        task.add_done_callback(self._finished)

    def _finished(self, task: "asyncio.Task[object]") -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            logger.error("the local agent loop failed: %s", describe(task.exception()))  # type: ignore[arg-type]

    async def aclose(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)


class _SnapshotBase:
    """The base files of a session over the demo's snapshot port: what the workspace started from."""

    def __init__(self, snapshots: SnapshotFilesPort, ref: SnapshotRefV1) -> None:
        self._snapshots, self._ref = snapshots, ref
        self._files: dict[str, bytes] | None = None

    async def _load(self) -> dict[str, bytes]:
        if self._files is None:
            self._files = {p: d async for p, d in self._snapshots.files(self._ref)}
        return self._files

    async def hashes(self) -> Mapping[str, str]:
        return {p: content_hash(d) for p, d in (await self._load()).items()}

    async def read(self, path: str) -> bytes | None:
        return (await self._load()).get(path)


@dataclass
class LocalAgent:
    commands: AgentCommands
    cipher: EventCipher
    scheduler: LocalScheduler
    sandbox: SandboxPort = field(repr=False)
    worker: AgentWorker | None = None
    journal: AgentJournal | None = None


def build_local_agent(
    factory: async_sessionmaker[AsyncSession],
    key: bytes | None = None,
    model: AgentModelPort | None = None,
    *,
    snapshots: SnapshotFilesPort | None = None,
    exec_script: Callable[[ExecRequestV1, Mapping[str, bytes]], ScriptedExec] | None = None,
    policy: PolicyV1 | None = None,
    sandbox: SandboxPort | None = None,
    image: str = "local-demo",
    durable_wakeups: bool = False,
    command_factory: async_sessionmaker[AsyncSession] | None = None,
) -> LocalAgent:
    """The agent loop, its commands and its scheduler over one database role.

    The commands and the loop use separate lease owners, as an API process and a worker would. The key
    protects the events and the journal (``model`` replaces the scripted demo model; ``snapshots``, ``exec_script`` and ``policy`` let an
    evaluation run its own workspace); with no key a fresh one is made, so a restart cannot read the
    previous run's sessions (fine for local use).
    """
    key = key or os.urandom(32)
    cipher = EventCipher(key)
    log = AgentEventLog(cipher)
    if sandbox is None:
        fake = FakeSandbox(snapshots or DemoSnapshots())
        fake.script_all(exec_script or _run)
        sandbox = fake
    journal = AgentJournal(factory, JournalCipher(hashlib.sha256(key + b"journal").digest()))
    audit = AuditLog()
    kill = KillSwitch(factory)
    approvals = ApprovalService(factory, log, audit)
    workspaces = WorkspaceService(factory, sandbox, image=image, log=log)
    source = snapshots or DemoSnapshots()

    async def base_files(row: SessionRow) -> _SnapshotBase:
        ref = SnapshotRefV1(
            org_id=row.org_id, repository_id=row.repository_id, snapshot_id=row.snapshot_id
        )
        return _SnapshotBase(source, ref)

    deps = AgentDeps(
        factory,
        log,
        journal,
        SessionControl(factory, log, "local-worker"),
        approvals,
        model or DemoAgentModel(),
        sandbox,
        workspaces,
        base_files=base_files,
        policy=policy or PolicyV1(),
        local_workflow_routing=(
            os.environ.get("AGENT_WORKFLOW_ROUTING", "local" if durable_wakeups else "off")
            == "local"
        ),
        mcp_evidence_factory=factory if os.environ.get("AGENT_MCP_EVIDENCE") == "1" else None,
        model_images=os.environ.get("AGENT_MODEL_IMAGES") == "1",
        kill=kill,
        audit=audit,
        limits=LimitService(
            factory,
            # The local demo is for one person trying things (and for the connected browser specs, which open a
            # session each), so the hourly allowances are generous. The production defaults are unchanged.
            limits=AgentLimits(session=Bucket(1000, 1.0), terminal=Bucket(1000, 1.0)),
            usage=UsageRecorder(),
        ),
    )
    if isinstance(sandbox, DevContainerSandbox):
        deps.preview_target = sandbox.port_target
        browser_image = os.environ.get("AGENT_BROWSER_ACTIONS_IMAGE")
        browser_seccomp = os.environ.get("AGENT_BROWSER_ACTIONS_SECCOMP")
        if browser_image and browser_seccomp:
            deps.browser_actions = DockerBrowserActions(browser_image, Path(browser_seccomp))
        react_image = os.environ.get("AGENT_REACT_STARTER_IMAGE", "").strip()
        if react_image:
            deps.react_builder = DockerReactBuilder(react_image)
    runner = SessionRunner(deps)
    scheduler = LocalScheduler(runner)
    command_factory = command_factory or factory
    commands = AgentCommands(
        command_factory,
        log,
        SessionControl(factory, log, "local-api"),
        ApprovalService(command_factory, log, audit),
        None if durable_wakeups else scheduler,
        workspaces=deps.workspaces,
        checkpoints=runner.checkpoints,
        audit=deps.audit,
        kill=deps.kill,
        limits=deps.limits,
        base_files=deps.base_files,
    )
    worker = AgentWorker(factory, runner) if durable_wakeups else None
    return LocalAgent(commands, cipher, scheduler, sandbox, worker, journal)
