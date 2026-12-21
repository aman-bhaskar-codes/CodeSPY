"""The React build tool: what the container returns, how it is read, and what the tool says."""

import base64
import shutil
import subprocess

import pytest
from app.adapters.sandbox.react_builder import DockerReactBuilder, parse
from app.contracts.agent_tools import AgentToolResultV1, TestSummaryV1
from app.services.agent.done_gate import DoneGate
from app.services.agent.tools.react_build import (
    BuildResult,
    BuildStep,
    ReactBuildUnavailableError,
    _failure,
)

IMAGE = "codespy-react-starter:local"


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def good_answer(**extra):
    return {
        "steps": [
            {"name": "typecheck", "ok": True, "log": ""},
            {"name": "test", "ok": True, "log": "1 test(s) passed"},
            {"name": "build", "ok": True, "log": "built"},
        ],
        "tests": {"passed": 1, "failed": 0},
        "dist": [
            {"path": "index.html", "b64": b64(b"<html></html>")},
            {"path": "assets/index-abc.js", "b64": b64(b"console.log(1)")},
        ],
        **extra,
    }


def test_a_good_answer_becomes_a_build_with_its_files_and_test_counts():
    built = parse(good_answer())
    assert [s.name for s in built.steps] == ["typecheck", "test", "build"]
    assert (built.passed, built.failed) == (1, 0)
    assert built.dist == {"index.html": b"<html></html>", "assets/index-abc.js": b"console.log(1)"}


def test_a_failed_step_carries_no_files():
    raw = good_answer()
    raw["steps"][0] = {"name": "typecheck", "ok": False, "log": "error TS2322"}
    raw["steps"] = raw["steps"][:1]
    raw["dist"] = []
    built = parse(raw)
    assert not built.steps[0].ok and built.dist == {}


@pytest.mark.parametrize(
    "mutate",
    [
        lambda r: r.update(steps=[]),
        lambda r: r["steps"][0].update(name="rm -rf"),
        lambda r: r["steps"][0].update(ok="yes"),
        lambda r: r.update(dist=[]),
        lambda r: r["dist"].append({"path": "../escape.js", "b64": b64(b"x")}),
        lambda r: r["dist"].append({"path": ".env", "b64": b64(b"x")}),
        lambda r: r["dist"].append({"path": "/etc/passwd", "b64": b64(b"x")}),
        lambda r: r["dist"].append({"path": "a//b.js", "b64": b64(b"x")}),
        lambda r: r["dist"].append({"path": "x.js", "b64": "!!!"}),
        lambda r: r.update(dist=[{"path": "app.js", "b64": b64(b"x")}]),  # no index.html
        lambda r: r.update(dist=[{"path": f"f{n}.js", "b64": b64(b"x")} for n in range(70)]),
        lambda r: r["dist"].append({"path": "big.bin", "b64": b64(b"x" * (5 * 1024 * 1024))}),
    ],
)
def test_a_malformed_or_unsafe_answer_is_refused(mutate):
    raw = good_answer()
    mutate(raw)
    with pytest.raises(ReactBuildUnavailableError):
        parse(raw)
    with pytest.raises(ReactBuildUnavailableError):
        parse("not an object")


def test_a_missing_package_is_explained_as_not_installed_not_as_a_typo():
    step = BuildStep(
        "typecheck", False, "src/App.tsx(1,15): error TS2307: Cannot find module 'lodash'"
    )
    result = _failure(step, BuildResult([step]))
    assert result.status == "invalid" and result.error_code == "react_build_failed"
    assert "lodash" in result.content and "cannot download" in result.content
    relative = BuildStep("typecheck", False, "Cannot find module './Missing' or its types")
    assert "cannot download" not in _failure(relative, BuildResult([relative])).content


def test_a_failing_test_step_reports_the_counts_for_the_gate():
    step = BuildStep("test", False, "counts: expected 1 to be 2")
    result = _failure(step, BuildResult([step], passed=2, failed=1))
    assert result.tests is not None and (result.tests.passed, result.tests.failed) == (2, 1)


def test_a_passing_build_with_tests_is_proof_and_one_without_tests_or_after_an_edit_is_not():
    passed = AgentToolResultV1(
        status="ok",
        tests=TestSummaryV1(runner="vitest", passed=2, failed=0, skipped=0, failures=()),
    )
    none = AgentToolResultV1(
        status="ok",
        tests=TestSummaryV1(runner="vitest", passed=0, failed=0, skipped=0, failures=()),
    )
    gate = DoneGate()
    gate.observe("create_file", AgentToolResultV1(status="ok"))
    gate.observe("build_react_app", none)
    assert gate.at_finish().kind == "repair"  # a build that ran no tests proves nothing
    gate = DoneGate()
    gate.observe("create_file", AgentToolResultV1(status="ok"))
    gate.observe("build_react_app", passed)
    assert gate.at_finish().kind == "finish"
    gate.observe("apply_patch", AgentToolResultV1(status="ok"))
    assert gate.at_finish().kind == "repair"  # the bundle in public/ is now out of date


def image_ready() -> bool:
    if shutil.which("docker") is None:
        return False
    done = subprocess.run(  # noqa: S603
        ["docker", "image", "inspect", IMAGE],  # noqa: S607
        capture_output=True,
        check=False,
        timeout=20,
    )
    return done.returncode == 0


needs_image = pytest.mark.skipif(not image_ready(), reason="needs Docker and the starter image")
APP = b"export function App() { return <h1>Hello</h1>; }\n"
TEST = (
    b"import { render, screen } from '@testing-library/react';\nimport { App } from './App';\n"
    b"test('greets', () => { render(<App />); "
    b"expect(screen.getByRole('heading', { name: 'Hello' })).toBeInTheDocument(); });\n"
)


@needs_image
async def test_the_real_image_builds_a_good_project_and_returns_the_bundle():
    built = await DockerReactBuilder(IMAGE).build({"src/App.tsx": APP, "src/App.test.tsx": TEST})
    assert all(step.ok for step in built.steps) and (built.passed, built.failed) == (1, 0)
    assert "index.html" in built.dist and any(n.startswith("assets/") for n in built.dist)


@needs_image
async def test_the_real_image_stops_at_the_first_failing_step_and_names_it():
    typo = b"export function App() { const n: number = 'x'; return <h1>{n}</h1>; }\n"
    built = await DockerReactBuilder(IMAGE).build({"src/App.tsx": typo})
    assert [(s.name, s.ok) for s in built.steps] == [("typecheck", False)]
    assert "TS2322" in built.steps[0].log and built.dist == {}
    wrong = TEST.replace(b"'Hello'", b"'Goodbye'")
    failing = await DockerReactBuilder(IMAGE).build({"src/App.tsx": APP, "src/App.test.tsx": wrong})
    assert [(s.name, s.ok) for s in failing.steps][-1] == ("test", False)
    assert failing.failed == 1


@needs_image
async def test_the_real_image_ignores_paths_outside_the_allowlist_and_the_projects_own_config():
    hostile = {
        "src/App.tsx": APP,
        "package.json": b'{"scripts": {"build": "touch /tmp/pwned"}}',
        "vite.config.ts": b"throw new Error('project config must not run')",
        "../escape.ts": b"x",
        ".env": b"SECRET=1",
    }
    built = await DockerReactBuilder(IMAGE).build(hostile)
    assert all(step.ok for step in built.steps)  # builds from the image's own fixed config
