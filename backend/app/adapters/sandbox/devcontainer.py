# ruff: noqa: E501
"""The dev-container sandbox (DE-1): one long-lived container per session instead of one per command.

It is the Docker sandbox with a different way of running things. ``acquire`` starts a container that
stays up (the same isolation flags: no network, read-only root, non-root, no capabilities, memory and
pid limits) and every command, and every terminal, is a ``docker exec`` into it. So a process a person
starts in one shell is still there when the shell closes, and the next command, the agent's
included, runs in the same place and sees it. The workspace is still the host folder the base class
keeps (bind-mounted at /workspace), so files, revisions, checkpoints and the disk quota are unchanged.

A command's process is killed alone (by its tree), never the container, except on ``release`` (and the
kill switch that calls it). ``processes`` lists what runs in the container, for the agent and the
Ports view later.
"""

import asyncio
import json
from uuid import UUID

from app.adapters.sandbox.docker import LABEL, DockerSandbox, _Sandbox
from app.contracts.workspace import ExecRequestV1, SandboxHandleV1, SandboxSpecV1
from app.ports.sandbox import SandboxUnavailable

PIDS_DIR = "/tmp/.cs"  # noqa: S108 - the container's own tmpfs

# Runs inside the container as the command's launcher: record the pid, then become the command.
LAUNCH = f'mkdir -p {PIDS_DIR}; echo $$ > "{PIDS_DIR}/$0"; exec "$@"'

# Kill one command and everything below it (found through /proc), then forget its pid file.
_KILL_TEMPLATE = r"""
import os, signal, sys
name = sys.argv[1]
path = os.path.join("%s", name)
try:
    root = int(open(path).read().strip())
except (OSError, ValueError):
    sys.exit(0)
parents = {}
for entry in os.listdir("/proc"):
    if entry.isdigit():
        try:
            parents[int(entry)] = int(open(f"/proc/{entry}/stat").read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            pass
doomed, frontier = {root}, [root]
while frontier:
    current = frontier.pop()
    for pid, parent in parents.items():
        if parent == current and pid not in doomed:
            doomed.add(pid)
            frontier.append(pid)
for pid in doomed:
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass
try:
    os.remove(path)
except OSError:
    pass
"""
_KILL = _KILL_TEMPLATE.replace("%s", PIDS_DIR)

_LIST = r"""
import json, os
rows = []
for entry in os.listdir("/proc"):
    if not entry.isdigit() or int(entry) == os.getpid():
        continue
    try:
        stat = open(f"/proc/{entry}/stat").read()
        rest = stat.rsplit(")", 1)[1].split()
        cmd = open(f"/proc/{entry}/cmdline", "rb").read().split(b"\0")
        rows.append({"pid": int(entry), "ppid": int(rest[1]), "name": stat.split("(", 1)[1].rsplit(")", 1)[0],
                     "argv": [c.decode("utf-8", "replace") for c in cmd if c][:16]})
    except (OSError, ValueError, IndexError):
        pass
print(json.dumps(rows))
"""


class DevContainerSandbox(DockerSandbox):
    """``DockerSandbox`` that keeps one container per session and runs everything inside it."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self._containers: dict[UUID, str] = {}  # handle id -> container name

    async def acquire(self, spec: SandboxSpecV1) -> SandboxHandleV1:
        handle = await super().acquire(spec)
        sbx = self._resolve(handle)
        await self._ensure_container(sbx)
        return handle

    async def processes(self, handle: SandboxHandleV1) -> list[dict[str, object]]:
        """What runs in the session's container (pid, parent, name, argv)."""
        sbx = self._resolve(handle)
        name = self._containers.get(sbx.handle_id)
        if name is None:
            return []
        code, out, _ = await self._run_docker("exec", name, "python3", "-c", _LIST, check=False)
        if code != 0:
            raise SandboxUnavailable("the dev container is not running")
        rows: list[dict[str, object]] = json.loads(out.decode() or "[]")
        return [r for r in rows if r["pid"] != 1]

    async def kill_process(self, handle: SandboxHandleV1, pid: int) -> bool:
        """Kill one process of the session's container (SIGKILL); True when it existed."""
        sbx = self._resolve(handle)
        name = self._containers.get(sbx.handle_id)
        if name is None or pid <= 1:
            return False
        code, _, _ = await self._run_docker(
            "exec",
            name,
            "python3",
            "-c",
            "import os,signal,sys; os.kill(int(sys.argv[1]), signal.SIGKILL)",
            str(pid),
            check=False,
        )
        return code == 0

    async def release(self, handle: SandboxHandleV1) -> None:
        name = self._containers.pop(handle.id, None)
        if name is not None:
            await self._run_docker("rm", "-f", name, check=False)
        await super().release(handle)

    # --- hooks ---------------------------------------------------------------------------------

    def _run_args(self, sbx: _Sandbox, name: str, request: ExecRequestV1, cwd: str) -> list[str]:
        container = self._containers.get(sbx.handle_id)
        if container is None:  # not started yet: the base form, used to start the container
            return super()._run_args(sbx, name, request, cwd)
        workdir = "/workspace" if cwd == "." else f"/workspace/{cwd}"
        args = ["exec", "--workdir", workdir]
        for key, value in request.env.items():
            args += ["--env", f"{key}={value}"]
        return [*args, container, "sh", "-c", LAUNCH, name, *request.argv]

    async def _kill(self, sbx: _Sandbox, name: str) -> None:
        container = self._containers.get(sbx.handle_id)
        if container is None:
            return
        await self._run_docker("exec", container, "python3", "-c", _KILL, name, check=False)

    async def _discard(self, sbx: _Sandbox, name: str) -> None:
        await self._kill(sbx, name)

    # --- internals -----------------------------------------------------------------------------

    async def _ensure_container(self, sbx: _Sandbox) -> None:
        name = f"codespy-dev-{sbx.spec.session_id}"
        async with sbx.lock:
            code, out, _ = await self._run_docker(
                "inspect", "-f", "{{.State.Running}}", name, check=False
            )
            if code == 0 and out.strip() == b"true":
                self._containers[sbx.handle_id] = name
                return
            await self._run_docker("rm", "-f", name, check=False)
            base = super()._run_args(sbx, name, ExecRequestV1(argv=("sleep", "infinity")), ".")
            args = [a for a in base if a != "--rm"]
            args.insert(1, "-d")
            await self._run_docker(*args)
            self._containers[sbx.handle_id] = name
            await asyncio.sleep(0)


__all__ = ["LABEL", "DevContainerSandbox"]
