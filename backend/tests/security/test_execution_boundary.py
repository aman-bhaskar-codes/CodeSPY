# ruff: noqa: E501
"""Only reviewed modules may start a process, and only the sandbox adapters may run uploaded code (SEC-2).

ADR 0008 decision 1: uploaded source runs only inside an execution sandbox tier, never in the API, worker,
analyzer or scanner processes. This walks every module under ``backend/app`` and fails when one that is not
on ``process_allowlist.toml`` can start a process, when a listed module does more than it was reviewed for,
or when a module outside ``adapters/sandbox/`` claims to execute uploaded code.
"""

import tomllib
from pathlib import Path

import pytest

from tests.security.process_scan import scan_source

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app"
ALLOWLIST = Path(__file__).with_name("process_allowlist.toml")
SANDBOX_PREFIX = "app/adapters/sandbox/"
WHAT_RUNS = {
    "sandbox container",
    "pinned analysis tool in no-network container",
    "pinned local tool on admitted files",
    "in-repo module from a fixed table",
}


def allowlist() -> dict[str, dict[str, object]]:
    return tomllib.loads(ALLOWLIST.read_text())


def kind(what: str) -> str:
    return "dynamic_import" if "computed name" in what else "process"


def modules() -> list[Path]:
    return sorted(p for p in APP.rglob("*.py") if "__pycache__" not in p.parts)


def relative(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def violations(sources: dict[str, str], listed: dict[str, dict[str, object]]) -> list[str]:
    problems: list[str] = []
    for name, source in sources.items():
        kinds = {kind(f.what) for f in scan_source(source)}
        if not kinds:
            continue
        entry = listed.get(name)
        if entry is None:
            first = scan_source(source)[0]
            problems.append(
                f"{name}:{first.line}: {first.what}, and the module is not on the allowlist"
            )
        elif not kinds <= {str(entry.get("allows"))}:
            problems.append(
                f"{name}: does {sorted(kinds)}, reviewed only for {entry.get('allows')}"
            )
    return problems


def test_only_reviewed_modules_can_start_a_process():
    sources = {relative(p): p.read_text() for p in modules()}
    assert violations(sources, allowlist()) == []


def test_every_allowlist_entry_is_current_and_complete():
    listed = allowlist()
    names = {relative(p) for p in modules()}
    for name, entry in listed.items():
        assert name in names, f"{name} is on the allowlist but no longer exists"
        assert scan_source((ROOT / name).read_text()), f"{name} no longer needs its allowlist entry"
        assert entry["allows"] in {"process", "dynamic_import"}, name
        assert entry["what_runs"] in WHAT_RUNS, name
        assert isinstance(entry["executes_uploaded_code"], bool), name
        assert len(str(entry["reason"])) >= 40, f"{name} needs a real reason"


def test_only_the_sandbox_adapters_may_execute_uploaded_code():
    listed = allowlist()
    executing = {n for n, e in listed.items() if e["executes_uploaded_code"]}
    assert executing, "the sandbox adapters are the only place uploaded code runs"
    assert all(n.startswith(SANDBOX_PREFIX) for n in executing)
    for name, entry in listed.items():
        if name.startswith(SANDBOX_PREFIX):
            assert entry["what_runs"] == "sandbox container", name
        elif entry["what_runs"] == "sandbox container":
            pytest.fail(f"{name} claims a sandbox container outside adapters/sandbox/")


def test_a_new_module_that_calls_subprocess_run_fails_the_check():
    bad = "import subprocess\n\ndef go():\n    return subprocess.run(['x'])\n"
    problems = violations({"app/services/evil.py": bad}, allowlist())
    assert problems and "not on the allowlist" in problems[0]


@pytest.mark.parametrize(
    "source",
    [
        "import subprocess as sp\nsp.Popen(['x'])\n",
        "from subprocess import run\nrun(['x'])\n",
        "import os\nos.system('x')\n",
        "import os\nos.execv('/bin/x', ['x'])\n",
        "from os import popen\npopen('x')\n",
        "import asyncio\nasync def f():\n    await asyncio.create_subprocess_shell('x')\n",
        "import asyncio as a\nasync def f():\n    await a.create_subprocess_exec('x')\n",
        "async def f(loop):\n    await loop.subprocess_exec(None, 'x')\n",
        "import pty\npty.spawn('x')\n",
        "__import__('subprocess').run(['x'])\n",
        "import importlib\nimportlib.import_module('subprocess')\n",
        "import importlib\ndef f(name):\n    return importlib.import_module(name)\n",
    ],
)
def test_the_scan_sees_each_way_of_starting_a_process(source):
    assert scan_source(source)


def test_the_scan_leaves_ordinary_code_alone():
    ok = "import os\nimport asyncio\n\nasync def f():\n    await asyncio.sleep(1)\n    return os.path.join('a', 'b')\n"
    assert scan_source(ok) == []


def test_a_listed_module_that_gains_a_process_it_was_not_reviewed_for_fails():
    listed = {"app/x.py": {"allows": "dynamic_import"}}
    problems = violations({"app/x.py": "import subprocess\n"}, listed)
    assert problems and "reviewed only for dynamic_import" in problems[0]
