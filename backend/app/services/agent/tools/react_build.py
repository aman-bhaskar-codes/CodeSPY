"""Build the session's React app in an offline container and put the result in ``public/``.

The agent writes ``src/`` (and may write ``index.html``); the pinned starter image supplies the
config, the page shell and every package. Nothing is downloaded and no package script runs. The tool
typechecks, runs the project's tests and makes the production bundle, then writes the bundle where
``start_static_preview`` serves it. Only a build whose three steps all passed is a success, so a
success is also the proof the done-gate wants for a React project.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

from app.contracts.agent_tools import AgentToolArgs, AgentToolResultV1, TestSummaryV1
from app.contracts.workspace import FileChangeV1
from app.ports.sandbox import SandboxError
from app.services.agent.tools.base import ToolContext, fail, succeed
from app.services.agent.tools.exec_tools import ExecPlan, ExecTool

MAX_SOURCE_FILES = 200
MAX_SOURCE_FILE = 512 * 1024
MAX_SOURCE_TOTAL = 2 * 1024 * 1024
_SOURCE = re.compile(r"^(?:index\.html|src/[A-Za-z0-9_./-]{1,190}\.(?:tsx?|jsx?|css|json|svg))$")
_MISSING_PACKAGE = re.compile(
    r"Cannot find module '([^'./][^']*)'|Failed to resolve import \"([^\"./][^\"]*)\"",
    re.IGNORECASE,
)
NOT_INSTALLED = (
    "The offline starter has only react, react-dom and its test tools; it cannot download "
    "{names}. Write that part yourself with react and plain TypeScript."
)


@dataclass(frozen=True)
class BuildStep:
    name: str
    ok: bool
    log: str


@dataclass(frozen=True)
class BuildResult:
    steps: list[BuildStep]
    passed: int | None = None
    failed: int | None = None
    dist: Mapping[str, bytes] = field(default_factory=dict)


class ReactBuilder(Protocol):
    async def build(self, files: Mapping[str, bytes]) -> BuildResult:
        """Typecheck, test and build; raise ``ReactBuildUnavailableError`` if the sandbox failed."""
        ...


class ReactBuildUnavailableError(Exception):
    """The isolated builder could not run (no image, no Docker, a bad answer)."""


class BuildReactApp(ExecTool):
    name = "build_react_app"
    description = (
        "Build the React app in src/ with the offline starter: typecheck, run its tests, then make "
        "the production bundle and write it to public/ (start_static_preview serves it). Write "
        "src/App.tsx (export function App) and any other files under src/, with tests named "
        "*.test.tsx. index.html and src/main.tsx are supplied if you do not write them. Only "
        "react and react-dom are installed; nothing is downloaded. A success means typecheck, "
        "tests and the bundle all passed."
    )
    source = "builtin"
    args_model = AgentToolArgs
    timeout_seconds = 200
    max_argument_bytes = 64

    def __init__(self, builder: ReactBuilder) -> None:
        self.builder = builder

    async def prepare(self, ctx: ToolContext, args: AgentToolArgs) -> ExecPlan:
        return ExecPlan(
            argv=("build_react_app",),
            cwd=".",
            timeout_s=180,
            env={},
            shell=False,
            risk="medium",
            display="Build the React app in src/ offline (typecheck, tests, bundle) into public/",
            rule_key="build_react_app",
        )

    async def run_plan(self, ctx: ToolContext, plan: ExecPlan) -> AgentToolResultV1:
        try:
            files = await _sources(ctx)
        except (SandboxError, ValueError) as error:
            return fail("invalid", "react_sources_unreadable", str(error)[:300])
        if "src/App.tsx" not in files:
            return fail("invalid", "react_no_app", "Write src/App.tsx (export function App) first.")
        try:
            built = await self.builder.build(files)
        except ReactBuildUnavailableError:
            return fail(
                "unavailable", "react_build_unavailable", "The offline builder is not ready."
            )
        failing = next((step for step in built.steps if not step.ok), None)
        if failing is not None:
            return _failure(failing, built)
        try:
            written = await _publish(ctx, built.dist)
        except SandboxError as error:
            return fail("unavailable", "react_publish_failed", str(error)[:300])
        passed = built.passed or 0
        tests = TestSummaryV1(
            runner="vitest", passed=passed, failed=built.failed or 0, skipped=0, failures=()
        )
        notes = "" if passed else " No tests ran: add *.test.tsx files so the build is verified."
        result = succeed(
            f"Typecheck, {passed} test(s) and the production build passed. "
            f"Wrote {written} file(s) to public/. Start it with start_static_preview.{notes}",
            summary=f"React build passed ({passed} tests); output is in public/",
            data={"files": written, "tests_passed": passed},
        )
        return result.model_copy(update={"tests": tests})


async def _sources(ctx: ToolContext) -> dict[str, bytes]:
    listing = await ctx.sandbox.list_files(ctx.handle, ".")
    wanted = [e for e in listing.entries if _SOURCE.match(e.path)]
    if len(wanted) > MAX_SOURCE_FILES:
        raise ValueError("Too many files under src/.")
    files: dict[str, bytes] = {}
    total = 0
    for entry in wanted:
        if entry.size > MAX_SOURCE_FILE:
            raise ValueError(f"{entry.path} is too large to build.")
        data = await ctx.sandbox.read_bytes(ctx.handle, entry.path)
        total += len(data)
        if total > MAX_SOURCE_TOTAL:
            raise ValueError("The project's sources are too large to build.")
        files[entry.path] = data
    return files


def _failure(step: BuildStep, built: BuildResult) -> AgentToolResultV1:
    log = step.log.strip() or "(no output)"
    packages = sorted({a or b for a, b in _MISSING_PACKAGE.findall(log)})
    hint = "\n" + NOT_INSTALLED.format(names=", ".join(packages)) if packages else ""
    tests = None
    if step.name == "test" and built.failed:
        tests = TestSummaryV1(
            runner="vitest", passed=built.passed or 0, failed=built.failed, skipped=0, failures=()
        )
    result = fail(
        "invalid",
        "react_build_failed",
        f"The {step.name} step failed.\n{log[:1800]}{hint}\nFix this and build again.",
    )
    return result.model_copy(update={"tests": tests}) if tests else result


async def _publish(ctx: ToolContext, dist: Mapping[str, bytes]) -> int:
    """Replace the previous build in public/ with this one, in one atomic batch."""
    hashes = await ctx.sandbox.file_hashes(ctx.handle)
    changes = [
        FileChangeV1(
            op="write",
            path=f"public/{name}",
            expected_hash=hashes.get(f"public/{name}"),
            content=data,
        )
        for name, data in sorted(dist.items())
    ]
    keep = {f"public/{name}" for name in dist}
    changes += [
        FileChangeV1(op="delete", path=path, expected_hash=digest)
        for path, digest in sorted(hashes.items())
        if path.startswith("public/assets/") and path not in keep
    ]
    await ctx.sandbox.write_files(ctx.handle, tuple(changes))
    return len(dist)
