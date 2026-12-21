# ruff: noqa: E501, S108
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
import contextlib
import json
import secrets
import shutil
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from uuid import UUID

from app.adapters.sandbox import egress_proxy, git_credential_helper
from app.adapters.sandbox.docker import LABEL, DockerSandbox, _Sandbox
from app.adapters.sandbox.exec_bridge import ExecBridge
from app.adapters.sandbox.git_credentials import CredentialRelay, Handler
from app.adapters.sandbox.homes import HomeStore
from app.contracts.workspace import (
    ExecChunkV1,
    ExecRequestV1,
    SandboxHandleV1,
    SandboxSpecV1,
    SnapshotRefV1,
    WorkspaceRevisionV1,
)
from app.domain.errors import InvalidTransition, ScopeViolation
from app.domain.scope import TenantContext
from app.ports.git_source import GitSources
from app.ports.remote import RemoteTarget
from app.ports.sandbox import SandboxLimit, SandboxStateError, SandboxUnavailable

SERVER_SOCKET = "/tmp/.cs-server.sock"
SERVER_TOKEN_FILE = "/tmp/.cs-server-token"  # noqa: S105
MIN_PREVIEW_PORT = 1024  # below it are system services, not a person's dev server
HOME_DIR = "/home/sandbox"
HOME_CHECK_SECONDS = 30.0
PIDS_DIR = "/tmp/.cs"
#: The default author of a session repository, so a first commit works; the person or a later GitHub identity overrides it.
GIT_DEFAULT_NAME = "CodeSPY"
GIT_DEFAULT_EMAIL = "noreply@codespy.invalid"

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

_PROBE = "import socket,sys; s=socket.socket(socket.AF_UNIX); s.connect(sys.argv[1])"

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

    def __init__(
        self,
        *args: object,
        server_dir: Path | None = None,
        server_command: tuple[str, ...] = ("/opt/vscode-server/bin/codium-server",),
        homes: HomeStore | None = None,
        egress: bool = False,
        git: bool = False,
        git_sources: GitSources | None = None,
        git_credentials: Callable[[SandboxSpecV1], Handler | None] | None = None,
        **kwargs: object,
    ) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self._containers: dict[UUID, str] = {}  # handle id -> container name
        #: The VS Code server's files (mounted read-only at /opt/vscode-server) and the command that starts it.
        self._server_dir = server_dir
        self._server_command = server_command
        #: A person's home kept between sessions (DE-6); without it the home is a bounded tmpfs that goes with the container.
        self._homes = homes
        #: Network modes (DE-5): with it each session's container sits on a private network of its own (no route out) and an
        #: egress proxy container is attached for the modes that allow registries. Without it the container has no network at all.
        self._egress = egress
        #: GH-1: with ``git`` the workspace is a real Git working tree (a clone of ``git_sources``' repository when it has one,
        #: otherwise a new repository with one commit), on a branch of its own, with repository hooks off.
        self._git = git
        self._git_sources = git_sources
        #: GH-2: for each session, the broker's answer function (or None). With it the container's git asks the host for a short-lived token
        #: through a relay instead of holding any credential of its own.
        self._git_credentials = git_credentials
        self._relays: dict[UUID, CredentialRelay] = {}
        self._net_mode: dict[UUID, str] = {}
        self._home_checked: dict[UUID, float] = {}
        self._home_over: set[UUID] = set()
        self._tokens: dict[UUID, str] = {}
        self._bridges: dict[UUID, ExecBridge] = {}
        self._port_bridges: dict[tuple[UUID, int], ExecBridge] = {}

    async def acquire(self, spec: SandboxSpecV1) -> SandboxHandleV1:
        handle = await super().acquire(spec)
        sbx = self._resolve(handle)
        await self._ensure_container(sbx)
        # A home that is over its quota does not stop the session from opening (the person must be able to fix it);
        # it stops commands, which then say why.
        with contextlib.suppress(SandboxLimit):
            await self._check_home(sbx, force=True)
        await self._start_credentials(sbx)
        return handle

    def exec(self, handle: SandboxHandleV1, request: ExecRequestV1) -> AsyncIterator[ExecChunkV1]:
        return self._exec_in_home(handle, request)

    async def _exec_in_home(
        self, handle: SandboxHandleV1, request: ExecRequestV1
    ) -> AsyncIterator[ExecChunkV1]:
        await self._check_home(self._resolve(handle))
        async with contextlib.aclosing(super()._exec(handle, request)) as stream:
            async for chunk in stream:
                yield chunk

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

    async def port_target(self, org_id: UUID, session_id: UUID, port: int) -> RemoteTarget | None:
        """A host socket that leads to ``port`` on the session container's loopback (a person's dev server), for the
        preview. None when the session has no live container. Nothing listens on the host's network."""
        if not MIN_PREVIEW_PORT <= port <= 65535:
            return None
        sbx = self._live.get((org_id, session_id))
        if sbx is None or sbx.released:
            return None
        name = self._containers.get(sbx.handle_id)
        if name is None:
            return None
        async with sbx.lock:
            bridge = self._port_bridges.get((sbx.handle_id, port))
            if bridge is None or not bridge.started:
                bridge = ExecBridge(self._docker, name, f"tcp:{port}")
                await bridge.start()
                self._port_bridges[(sbx.handle_id, port)] = bridge
            return RemoteTarget(uds=bridge.path)

    async def remote_target(self, org_id: UUID, session_id: UUID) -> RemoteTarget | None:
        """Start the VS Code server in the session's container (once) and say how to reach it.

        The server listens on a Unix socket inside the container (``--socket-path``) and the container
        keeps no network; the host side is a bridge socket (see ``ExecBridge``). None when no server
        was configured, the session has no live sandbox, or the server did not become ready.
        """
        if self._server_dir is None:
            return None
        sbx = self._live.get((org_id, session_id))
        if sbx is None or sbx.released:
            return None
        name = self._containers.get(sbx.handle_id)
        if name is None:
            return None
        async with sbx.lock:
            token = self._tokens.get(sbx.handle_id)
            if token is None or not await self._server_ready(name):
                token = await self._start_server(name)
                self._tokens[sbx.handle_id] = token
                if not await self._wait_ready(name):
                    return None
            bridge = self._bridges.get(sbx.handle_id)
            if bridge is None or not bridge.started:
                bridge = ExecBridge(self._docker, name, SERVER_SOCKET)
                await bridge.start()
                self._bridges[sbx.handle_id] = bridge
            return RemoteTarget(token=token, uds=bridge.path)

    async def materialize(
        self, handle: SandboxHandleV1, snapshot: SnapshotRefV1
    ) -> WorkspaceRevisionV1:
        sbx = self._resolve(handle)
        first = sbx.materialized is None
        revision = await super().materialize(handle, snapshot)
        if first and self._git:
            async with sbx.lock:
                try:
                    await self._make_repository(sbx, snapshot)
                except BaseException:
                    # a workspace that is not what its commit says must not be used: start again from nothing
                    await asyncio.to_thread(sbx.tree.clear)
                    await asyncio.to_thread(shutil.rmtree, sbx.tree.root / ".git", True)
                    sbx.materialized = None
                    raise
                return await self._view(sbx, ())
        return revision

    async def _start_credentials(self, sbx: _Sandbox) -> None:
        if self._git_credentials is None:
            return
        relay = self._relays.get(sbx.handle_id)
        if relay is not None and relay.running:
            return
        handler = self._git_credentials(sbx.spec)
        container = self._containers.get(sbx.handle_id)
        if handler is None or container is None:
            return
        helper = f"/opt/codespy/{Path(git_credential_helper.__file__).name}"
        relay = CredentialRelay(self._docker, container, handler, helper)
        await relay.start()
        for _ in range(40):  # the relay is ready when its socket exists
            code, _, _ = await self._run_docker(
                "exec", container, "test", "-S", "/tmp/.cs-cred.sock", check=False
            )
            if code == 0:
                self._relays[sbx.handle_id] = relay
                return
            await asyncio.sleep(0.25)
        await relay.stop()
        raise SandboxUnavailable("the Git credential relay did not start")

    async def _git_run(
        self, container: str, *args: str, cwd: str = "/workspace"
    ) -> tuple[int, str]:
        """One ``git`` command in the container, repository hooks off whatever the repository's own configuration says."""
        code, out, err = await self._run_docker(
            "exec", "--workdir", cwd, container, "git", "-c", "core.hooksPath=/dev/null", *args,
            check=False,
        )  # fmt: skip
        return code, (out + err).decode(errors="replace").rstrip()

    async def _set_identity(self, container: str, spec: SandboxSpecV1 | None = None) -> None:
        """Give the repository a default author so a first commit works. It is repository-local: the person's own
        ``git config`` (or the GitHub identity of a later phase) overrides it, and it is never a credential."""
        name = (spec.git_author_name if spec else None) or GIT_DEFAULT_NAME
        email = (spec.git_author_email if spec else None) or GIT_DEFAULT_EMAIL
        for key, value in (("user.name", name), ("user.email", email)):
            code, message = await self._git_run(container, "config", key, value)
            if code != 0:
                raise SandboxStateError(f"git config {key} failed: {message[:200]}")

    async def _make_repository(self, sbx: _Sandbox, snapshot: SnapshotRefV1) -> None:
        container = self._containers.get(sbx.handle_id)
        if container is None:
            raise SandboxStateError("the dev container is not running")
        code, _ = await self._git_run(container, "--version")
        if code != 0:
            raise SandboxStateError("this image has no git: use the universal dev image")
        branch = f"codespy/{sbx.spec.session_id.hex[:8]}"
        source = await self._git_sources.source_for(snapshot) if self._git_sources else None
        if source is not None and source.local_path is None:
            raise SandboxStateError("remote Git sources need network access and a token (GH-2)")
        if source is None:
            steps = [
                ("init", "-q", "-b", "main"),
                ("add", "-A"),
                ("-c", f"user.name={GIT_DEFAULT_NAME}", "-c", f"user.email={GIT_DEFAULT_EMAIL}",
                 "commit", "-q", "--allow-empty", "-m", "Imported into CodeSPY"),
                ("switch", "-q", "-c", branch),
            ]  # fmt: skip
            for step in steps:
                code, message = await self._git_run(container, *step)
                if code != 0:
                    raise SandboxStateError(f"git {step[0]} failed: {message[:200]}")
            await self._git_run(container, "config", "core.hooksPath", "/dev/null")
            await self._set_identity(container, sbx.spec)
            return
        assert source.local_path is not None
        staging = sbx.tree.root / ".codespy-clone-src"
        await asyncio.to_thread(shutil.rmtree, staging, True)
        try:
            await asyncio.to_thread(shutil.copytree, source.local_path, staging, True)
            for step in (
                ("clone", "-q", "--no-checkout", "/workspace/.codespy-clone-src", "/tmp/codespy-clone"),
            ):  # fmt: skip
                code, message = await self._git_run(container, *step, cwd="/tmp")
                if code != 0:
                    raise SandboxStateError(f"git clone failed: {message[:200]}")
            moved, _, err = await self._run_docker(
                "exec", container, "sh", "-c",
                "rm -rf /workspace/.git && mv /tmp/codespy-clone/.git /workspace/.git && rm -rf /tmp/codespy-clone",
                check=False,
            )  # fmt: skip
            if moved != 0:
                raise SandboxStateError(
                    f"could not place the repository: {err.decode(errors='replace')[:200]}"
                )
        finally:
            await asyncio.to_thread(shutil.rmtree, staging, True)
        for step in (("reset", "-q", "--mixed", source.commit), ("switch", "-q", "-c", branch)):
            code, message = await self._git_run(container, *step)
            if code != 0:
                raise SandboxStateError(f"git {step[0]} failed: {message[:200]}")
        await self._git_run(container, "config", "core.hooksPath", "/dev/null")
        await self._set_identity(container, sbx.spec)
        # The snapshot's files must be the commit's files. Files the snapshot left out (admission skips some) are put back from the commit so
        # the repository is whole; a snapshot file that differs from the commit, or is not in it, means the evidence and the repository disagree.
        code, status = await self._git_run(
            container, "status", "--porcelain=v1", "--untracked-files=all"
        )
        changed = [line for line in status.splitlines() if line and not line.startswith(" D")]
        if changed:
            shown = ", ".join(line[3:] for line in changed[:5])
            raise SandboxStateError(
                f"the workspace differs from commit {source.commit[:12]}: {shown}"
            )
        if status:
            await self._git_run(container, "checkout", "--", ".")

    @staticmethod
    def _network_name(session_id: UUID) -> str:
        return f"codespy-net-{session_id}"

    @staticmethod
    def _proxy_name(session_id: UUID) -> str:
        return f"codespy-egress-{session_id}"

    def network_mode(self, handle: SandboxHandleV1) -> str:
        sbx = self._resolve(handle)
        return self._net_mode.get(sbx.handle_id, "off")

    async def set_network(
        self, handle: SandboxHandleV1, mode: str, extra_hosts: tuple[str, ...] = ()
    ) -> str:
        """Switch a session's network mode: ``off`` (nothing reachable), ``registries`` (the package registries and Git hosts
        through the egress proxy) or ``org`` (those plus the organisation's own hosts). Returns the mode now in force."""
        if mode not in ("off", "registries", "org"):
            raise SandboxStateError("unknown network mode")
        if not self._egress:
            raise SandboxStateError("network modes are not enabled")
        sbx = self._resolve(handle)
        proxy = self._proxy_name(sbx.spec.session_id)
        async with sbx.lock:
            await self._run_docker("rm", "-f", proxy, check=False)  # any mode starts from no proxy
            if mode == "off":
                self._net_mode[sbx.handle_id] = "off"
                return "off"
            hosts = list(egress_proxy.REGISTRIES) + (list(extra_hosts) if mode == "org" else [])
            for host in hosts:
                if not egress_proxy.host_allowed(host, [host]):
                    raise SandboxStateError("an allowlist entry must be a host name")
            uid, _, gid = self._user.partition(":")
            await self._run_docker(
                "run", "-d", "--name", proxy,
                "--label", f"{LABEL}=1", "--label", f"{LABEL}.marker={self._marker}",
                "--label", f"{LABEL}.org={sbx.spec.org_id}", "--label", f"{LABEL}.session={sbx.spec.session_id}",
                "--network", self._network_name(sbx.spec.session_id), "--network-alias", "egress",
                "--read-only", "--user", f"{uid}:{gid or uid}", "--cap-drop", "ALL",
                "--security-opt", "no-new-privileges", "--memory", "128m", "--pids-limit", "128",
                "--log-driver", "json-file", "--log-opt", "max-size=1m",
                "--mount", f"type=bind,src={egress_proxy.__file__},dst=/egress/egress_proxy.py,readonly",
                "--env", f"EGRESS_ALLOW={','.join(hosts)}", "--env", f"EGRESS_SESSION={sbx.spec.session_id}",
                sbx.spec.image, "python3", "/egress/egress_proxy.py",
            )  # fmt: skip
            await self._run_docker(
                "network", "connect", "bridge", proxy
            )  # the proxy alone has a way out
            for _ in range(40):
                code, _, _ = await self._run_docker(
                    "exec", proxy, "python3", "-c",
                    "import socket; socket.create_connection(('127.0.0.1', 3128), 1)",
                    check=False,
                )  # fmt: skip
                if code == 0:
                    break
                await asyncio.sleep(0.25)
            else:
                await self._run_docker("rm", "-f", proxy, check=False)
                raise SandboxUnavailable("the egress proxy did not start")
            self._net_mode[sbx.handle_id] = mode
            return mode

    @property
    def homes(self) -> HomeStore | None:
        return self._homes

    def home_in_use(self, org_id: UUID, principal_id: UUID) -> bool:
        """Whether a live dev container of this person in this organisation has their home mounted."""
        return any(
            sbx.spec.org_id == org_id and sbx.spec.principal_id == principal_id and not sbx.released
            for sbx in self._live.values()
        )

    async def stop_org(self, org_id: UUID) -> int:
        """The kill switch: stop every running dev container of an organisation at once; returns how many.

        The workspaces stay (this is a stop, not a release); the next ``acquire`` starts a fresh container.
        """
        for (org, _), sbx in list(self._live.items()):
            if org == org_id:
                bridge = self._bridges.pop(sbx.handle_id, None)
                if bridge is not None:
                    await bridge.stop()
                self._tokens.pop(sbx.handle_id, None)
                relay = self._relays.pop(sbx.handle_id, None)
                if relay is not None:
                    await relay.stop()
                for key in [k for k in self._port_bridges if k[0] == sbx.handle_id]:
                    await self._port_bridges.pop(key).stop()
        _, out, _ = await self._run_docker(
            "ps", "-q", "--filter", f"label={LABEL}.org={org_id}", check=False
        )
        ids = out.decode().split()
        if ids:
            await self._run_docker("kill", *ids, check=False)
        return len(ids)

    async def reap(self) -> None:
        """Remove what this adapter's marker started and did not finish: containers (the base class) and session networks."""
        await super().reap()
        if not self._marker:
            return
        _, out, _ = await self._run_docker(
            "network", "ls", "-q", "--filter", f"label={LABEL}.marker={self._marker}", check=False
        )
        for network in out.decode().split():
            await self._run_docker("network", "rm", network, check=False)

    async def release(self, handle: SandboxHandleV1) -> None:
        bridge = self._bridges.pop(handle.id, None)
        if bridge is not None:
            await bridge.stop()
        for key in [k for k in self._port_bridges if k[0] == handle.id]:
            await self._port_bridges.pop(key).stop()
        self._tokens.pop(handle.id, None)
        relay = self._relays.pop(handle.id, None)
        if relay is not None:
            await relay.stop()
        self._net_mode.pop(handle.id, None)
        name = self._containers.pop(handle.id, None)
        if name is not None:
            await self._run_docker("rm", "-f", name, check=False)
        if self._egress:
            sbx = self._by_handle.get(handle.id)
            if sbx is not None:
                await self._run_docker(
                    "rm", "-f", self._proxy_name(sbx.spec.session_id), check=False
                )
                await self._run_docker(
                    "network", "rm", self._network_name(sbx.spec.session_id), check=False
                )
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

    def _persistent_home(self, sbx: _Sandbox) -> bool:
        return self._homes is not None and sbx.spec.principal_id is not None

    async def _check_home(self, sbx: _Sandbox, *, force: bool = False) -> None:
        """Keep the home under its quota (evict old cache files); refuse commands while it is still over."""
        if not self._persistent_home(sbx):
            return
        assert self._homes is not None and sbx.spec.principal_id is not None
        now = asyncio.get_running_loop().time()
        recently = now - self._home_checked.get(sbx.handle_id, -1e9) < HOME_CHECK_SECONDS
        if not force and recently and sbx.handle_id not in self._home_over:
            return
        usage = await asyncio.to_thread(self._homes.enforce, sbx.spec.org_id, sbx.spec.principal_id)
        self._home_checked[sbx.handle_id] = now
        if usage.over_quota:
            self._home_over.add(sbx.handle_id)
            raise SandboxLimit("home_over_quota")
        self._home_over.discard(sbx.handle_id)

    async def _server_ready(self, name: str) -> bool:
        code, _, _ = await self._run_docker(
            "exec", name, "python3", "-c", _PROBE, SERVER_SOCKET, check=False
        )
        return code == 0

    async def _wait_ready(self, name: str, seconds: float = 40.0) -> bool:
        deadline = asyncio.get_running_loop().time() + seconds
        while asyncio.get_running_loop().time() < deadline:
            if await self._server_ready(name):
                return True
            await asyncio.sleep(0.5)
        return False

    async def _start_server(self, name: str) -> str:
        """Write a fresh connection token (through stdin, never an argument) and start the server."""
        token = secrets.token_urlsafe(32)
        write = await asyncio.create_subprocess_exec(
            self._docker,
            "exec",
            "-i",
            name,
            "sh",
            "-c",
            f"umask 077; cat > {SERVER_TOKEN_FILE}",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await write.communicate(token.encode())
        await self._run_docker(
            "exec",
            "-d",
            name,
            "sh",
            "-c",
            f"rm -f {SERVER_SOCKET}; exec {' '.join(self._server_command)} --socket-path {SERVER_SOCKET} "
            f"--connection-token-file {SERVER_TOKEN_FILE} --accept-server-license-terms --without-browser-ui "
            ">/dev/null 2>&1",
            check=False,
        )
        return token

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
            # A dev container is a place to build and run programs: Go runs test and `go run` binaries from /tmp, pip and
            # npm run build steps from the cache. So its scratch space may execute files (the workspace, a bind mount,
            # already can). Still nosuid, still a bounded tmpfs, still no network, read-only root and no capabilities.
            scratch = ("/tmp:", f"{HOME_DIR}:")
            args = [
                a.replace(",noexec", ",exec") if a.startswith(scratch) else a
                for a in base
                if a != "--rm"
            ]
            args.insert(1, "-d")
            if self._egress:
                net = self._network_name(sbx.spec.session_id)
                await self._run_docker("network", "rm", net, check=False)
                await self._run_docker(
                    "network", "create", "--internal", "--label", f"{LABEL}=1",
                    "--label", f"{LABEL}.marker={self._marker}", net,
                )  # fmt: skip
                at = args.index("--network")
                proxy_url = "http://egress:3128"
                args[at : at + 2] = ["--network", net]
                for key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
                    args[at:at] = ["--env", f"{key}={proxy_url}"]
                args[at:at] = [
                    "--env",
                    "NO_PROXY=localhost,127.0.0.1,::1",
                    "--env",
                    "no_proxy=localhost,127.0.0.1,::1",
                ]
            if self._git_credentials is not None:
                helper = f"/opt/codespy/{Path(git_credential_helper.__file__).name}"
                config = [
                    (
                        "credential.helper",
                        "",
                    ),  # forget any helper the image names: this one is the only source of a password
                    ("credential.helper", f"!python3 {helper}"),
                    (
                        "credential.useHttpPath",
                        "true",
                    ),  # the repository path reaches the helper, so the broker can check it
                ]
                at = args.index("--network") if "--network" in args else 2
                extra = [
                    "--mount",
                    f"type=bind,src={git_credential_helper.__file__},dst={helper},readonly",
                ]
                extra += [
                    "--env",
                    "GIT_TERMINAL_PROMPT=0",
                    "--env",
                    f"GIT_CONFIG_COUNT={len(config)}",
                ]
                for number, (key, value) in enumerate(config):
                    extra += [
                        "--env",
                        f"GIT_CONFIG_KEY_{number}={key}",
                        "--env",
                        f"GIT_CONFIG_VALUE_{number}={value}",
                    ]
                args[at:at] = extra
            if self._persistent_home(sbx):
                assert self._homes is not None and sbx.spec.principal_id is not None
                home = await asyncio.to_thread(
                    self._homes.ensure, sbx.spec.org_id, sbx.spec.principal_id
                )
                at = next(i for i, a in enumerate(args) if a.startswith(f"{HOME_DIR}:"))
                # the bounded tmpfs home is replaced by the person's own folder
                args[at - 1 : at + 1] = ["--mount", f"type=bind,src={home},dst={HOME_DIR}"]
            if self._server_dir is not None:
                args[2:2] = [
                    "--mount",
                    f"type=bind,src={self._server_dir},dst=/opt/vscode-server,readonly",
                ]
            await self._run_docker(*args)
            self._containers[sbx.handle_id] = name
            await asyncio.sleep(0)


class DevContainerTargets:
    """``RemoteTargets`` for the gateway: the VS Code server in the session's dev container."""

    def __init__(
        self,
        sandbox: DevContainerSandbox,
        open_workspace: Callable[[TenantContext, UUID], Awaitable[object]] | None = None,
    ) -> None:
        self._sandbox = sandbox
        self._open_workspace = open_workspace

    async def resolve(self, ctx: TenantContext, session_id: UUID) -> RemoteTarget | None:
        target = await self._sandbox.remote_target(ctx.org_id, session_id)
        if target is not None or self._open_workspace is None:
            return target
        try:
            await self._open_workspace(ctx, session_id)
        except (InvalidTransition, ScopeViolation, SandboxUnavailable, SandboxLimit):
            return None
        return await self._sandbox.remote_target(ctx.org_id, session_id)


__all__ = ["LABEL", "DevContainerSandbox", "DevContainerTargets"]
