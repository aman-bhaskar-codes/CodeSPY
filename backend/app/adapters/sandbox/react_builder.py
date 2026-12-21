"""Run the React starter's build in a one-off container with no network."""

import asyncio
import base64
import contextlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.services.agent.tools.react_build import (
    BuildResult,
    BuildStep,
    ReactBuildUnavailableError,
)

MAX_OUTPUT = 12 * 1024 * 1024
MAX_DIST_FILES = 60
MAX_DIST_BYTES = 4 * 1024 * 1024
STEP_NAMES = {"typecheck", "test", "build", "output", "input"}


class DockerReactBuilder:
    def __init__(self, image: str, seccomp: Path | None = None) -> None:
        self.image, self.seccomp = image, seccomp

    async def build(self, files: Mapping[str, bytes]) -> BuildResult:
        name = f"codespy-react-build-{uuid4().hex}"
        payload = json.dumps(
            {"files": [{"path": p, "b64": base64.b64encode(d).decode()} for p, d in files.items()]}
        ).encode()
        security = [f"--security-opt=seccomp={self.seccomp}"] if self.seccomp else []
        try:
            process = await asyncio.create_subprocess_exec(
                "docker", "run", "--rm", "--pull=never", "--interactive", "--name", name,
                "--label", "codespy.react.build=1", "--network=none", "--read-only",
                "--cap-drop=ALL", "--security-opt=no-new-privileges", *security,
                "--user=node", "--memory=1g", "--pids-limit=256", "--cpus=2",
                "--tmpfs=/work:rw,nosuid,nodev,size=256m,mode=1777",
                "--tmpfs=/tmp:rw,nosuid,nodev,size=128m,mode=1777",
                "--env=HOME=/tmp", "-w", "/work", "--", self.image,
                "node", "/starter/build.cjs",
                limit=MAX_OUTPUT,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )  # fmt: skip
        except OSError:
            raise ReactBuildUnavailableError from None
        try:
            async with asyncio.timeout(170):
                output, _ = await process.communicate(payload)
            if process.returncode or len(output) > MAX_OUTPUT:
                raise ReactBuildUnavailableError
            return parse(json.loads(output))
        except (TimeoutError, ValueError, OSError):
            raise ReactBuildUnavailableError from None
        finally:
            if process.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    process.kill()
                await _remove(name)


async def _remove(name: str) -> None:
    cleanup = await asyncio.create_subprocess_exec(
        "docker", "container", "rm", "--force", name,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
    )  # fmt: skip
    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(5):
            await cleanup.wait()


def parse(raw: Any) -> BuildResult:
    """A well-formed answer from the container, or ``ReactBuildUnavailableError``."""
    if not isinstance(raw, dict) or not isinstance(raw.get("steps"), list) or not raw["steps"]:
        raise ReactBuildUnavailableError
    steps = []
    for item in raw["steps"]:
        if (
            not isinstance(item, dict)
            or item.get("name") not in STEP_NAMES
            or type(item.get("ok")) is not bool
            or not isinstance(item.get("log"), str)
        ):
            raise ReactBuildUnavailableError
        steps.append(BuildStep(item["name"], item["ok"], item["log"][:3000]))
    tests = raw.get("tests")
    passed = failed = None
    if isinstance(tests, dict) and all(type(tests.get(k)) is int for k in ("passed", "failed")):
        passed, failed = tests["passed"], tests["failed"]
    dist: dict[str, bytes] = {}
    if all(step.ok for step in steps):
        listed = raw.get("dist")
        if not isinstance(listed, list) or not 0 < len(listed) <= MAX_DIST_FILES:
            raise ReactBuildUnavailableError
        total = 0
        for item in listed:
            path = item.get("path") if isinstance(item, dict) else None
            if not isinstance(path, str) or not _safe(path):
                raise ReactBuildUnavailableError
            try:
                data = base64.b64decode(item["b64"], validate=True)
            except (KeyError, TypeError, ValueError):
                raise ReactBuildUnavailableError from None
            total += len(data)
            dist[path] = data
        if total > MAX_DIST_BYTES or "index.html" not in dist:
            raise ReactBuildUnavailableError
    return BuildResult(steps, passed, failed, dist)


def _safe(path: str) -> bool:
    parts = path.split("/")
    return (
        0 < len(path) <= 200
        and not path.startswith("/")
        and all(part not in {"", ".", ".."} and not part.startswith(".") for part in parts)
    )
