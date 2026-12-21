"""The pinned React starter: its lockfile obeys the rules, the inventory is current, and the real
image builds offline (skipped without Docker and the built image)."""

import copy
import shutil
import subprocess
from pathlib import Path

import pytest
from evals.agent import starter_lock

ROOT = Path(__file__).resolve().parents[4]
STARTER = ROOT / "infra/starters/react"
IMAGE = "codespy-react-starter:local"


def test_the_starters_lockfile_meets_every_rule():
    manifest, lock = starter_lock.load(STARTER)
    assert starter_lock.problems(manifest, lock) == []


def test_the_reviewed_inventory_is_exactly_what_the_lockfile_installs():
    _, lock = starter_lock.load(STARTER)
    assert (STARTER / "INVENTORY.txt").read_text() == starter_lock.inventory(lock)


def test_the_dockerfile_installs_from_the_lockfile_without_running_package_scripts():
    text = (STARTER / "Dockerfile").read_text()
    assert "npm ci --ignore-scripts" in text and "npm install" not in text
    assert text.count("RUN ") == 1  # the only step that reaches the network


@pytest.mark.parametrize(
    ("mutate", "expected"),
    [
        (lambda m, lk: m["dependencies"].update(react="^19.0.0"), "not pinned"),
        (lambda m, lk: m["devDependencies"].update(vite="latest"), "not pinned"),
        (
            lambda m, lk: lk["packages"]["node_modules/react"].update(
                resolved="https://evil.example/react.tgz"
            ),
            "npm registry",
        ),
        (lambda m, lk: lk["packages"]["node_modules/react"].pop("integrity"), "no integrity"),
        (lambda m, lk: lk["packages"]["node_modules/react"].pop("license"), "no license"),
        (
            lambda m, lk: lk["packages"]["node_modules/react"].update(hasInstallScript=True),
            "install script nobody reviewed",
        ),
    ],
)
def test_each_rule_catches_the_change_it_exists_for(mutate, expected):
    manifest, lock = starter_lock.load(STARTER)
    manifest, lock = copy.deepcopy(manifest), copy.deepcopy(lock)
    mutate(manifest, lock)
    assert any(expected in p for p in starter_lock.problems(manifest, lock))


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


@pytest.mark.skipif(not image_ready(), reason="needs Docker and the built starter image")
def test_the_built_image_typechecks_tests_and_builds_with_no_network():
    done = subprocess.run(  # noqa: S603
        ["bash", str(ROOT / "scripts/smoke_react_starter.sh"), IMAGE],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert done.returncode == 0, done.stdout[-1500:] + done.stderr[-500:]
    assert "react-starter-smoke: ok" in done.stdout


@pytest.mark.skipif(not image_ready(), reason="needs Docker and the built starter image")
def test_the_image_cannot_reach_the_network_and_does_not_need_to():
    done = subprocess.run(  # noqa: S603
        [  # noqa: S607
            "docker",
            "run",
            "--rm",
            "--pull=never",
            "--network=none",
            IMAGE,
            "node",
            "-e",
            "fetch('https://registry.npmjs.org/react').then(()=>process.exit(1),()=>process.exit(0))",
        ],
        capture_output=True,
        check=False,
        timeout=60,
    )
    assert done.returncode == 0
