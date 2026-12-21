"""The agent runtime for real repositories, composed from settings.

``local_runtime`` builds the agent over a demo workspace for trying the panel. This builds it over
admitted snapshots: files come from the verified source reader, commands run in the Docker sandbox
(no network, read-only root), the model is the one the settings name, and the audit trail, kill
switches, rate limits, spending cap and retention are all wired. Secrets come from the environment
only and never appear in a repr, a log line or an error.

The default scheduler runs the loop in the API process. Durable mode writes wakeups for a local
worker to consume separately.
"""

import base64
import binascii
import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.sandbox.browser_actions import DockerBrowserActions
from app.adapters.sandbox.devcontainer import DevContainerSandbox, DevContainerTargets
from app.adapters.sandbox.docker import DockerSandbox
from app.adapters.sandbox.preview_browser import DockerPreviewRenderer
from app.adapters.sandbox.react_builder import DockerReactBuilder
from app.contracts.workspace import SnapshotRefV1
from app.ports.agent_model import AgentModelPort
from app.ports.remote import RemoteTargets
from app.ports.sandbox import SandboxPort
from app.ports.source_reader import SourceReaderPort
from app.services.agent.approvals import ApprovalService
from app.services.agent.audit import AuditLog, KillSwitch
from app.services.agent.commands import AgentCommands
from app.services.agent.control import SessionControl, SessionRow
from app.services.agent.event_log import AgentEventLog, EventCipher
from app.services.agent.journal import AgentJournal, JournalCipher
from app.services.agent.limits import AgentLimits, LimitService
from app.services.agent.local_runtime import LocalScheduler
from app.services.agent.policy import PolicyV1
from app.services.agent.retention import AgentRetention, RetentionService
from app.services.agent.runner import AgentDeps, SessionRunner
from app.services.agent.snapshot_files import AdmittedBaseFiles, AdmittedSnapshotFiles
from app.services.agent.tools.ports import BaseFilesPort
from app.services.agent.workflow_shadow import WorkflowClassifier
from app.services.binary_agent_port import BoundBinaryFacts
from app.services.knowledge_graph.agent_port import BoundGraph
from app.services.research.search import SearxSearch
from app.services.usage import UsageRecorder
from app.services.workspace.service import WorkspaceService
from app.workers.agent_worker import AgentWorker


class SettingsError(ValueError):
    """The environment is missing something or holds something unusable. Never quotes a secret."""


@dataclass(frozen=True)
class AgentRuntimeSettings:
    event_key: SecretStr = field(repr=False)
    sandbox_image: str
    sandbox_root: Path
    model: Literal["gemini", "scripted", "ollama"] = "gemini"
    gemini_key: SecretStr | None = field(default=None, repr=False)
    gemini_models: Mapping[str, str] = field(default_factory=dict)
    limits: AgentLimits = field(default_factory=AgentLimits)
    retention: AgentRetention = field(default_factory=AgentRetention)
    #: Offer the graph tools and their prompt (``AGENT_KNOWLEDGE_GRAPH=1``); off until measured.
    knowledge_graph: bool = False
    binary_facts: bool = False
    mcp_evidence: bool = False
    preview_browser_image: str = ""
    browser_actions_image: str = ""
    browser_actions_seccomp: Path | None = None
    #: ``per_command`` starts a container for each command; ``dev_container`` keeps one per session
    #: (``AGENT_SANDBOX_MODE=dev_container``, DE-1) so a person's processes outlive a command.
    sandbox_mode: Literal["per_command", "dev_container"] = "per_command"
    #: The extracted VS Code server build (``AGENT_VSCODE_SERVER_DIR``) and the command that
    #: starts it inside the container; with a server, the session gateway can reach one (DE-2).
    vscode_server_dir: Path | None = None
    vscode_server_command: tuple[str, ...] = ("/opt/vscode-server/bin/code-server-oss",)
    #: Make each session's workspace a real Git working tree (``AGENT_SANDBOX_GIT=1``;
    #: dev-container mode and an image with git): GH-1.
    sandbox_git: bool = False
    durable_wakeups: bool = False
    ollama_model: str = ""
    local_workflow_routing: bool = False
    #: Show the model one review picture from a browser check (``AGENT_MODEL_IMAGES=1``, Gemini).
    model_images: bool = False
    #: The pinned React starter image (``AGENT_REACT_STARTER_IMAGE``); it enables the React stack.
    react_starter_image: str = ""
    #: The product's SearXNG (``AGENT_SEARXNG_URL``); with it, Agent drives sessions can research.
    searxng_url: str = ""

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "AgentRuntimeSettings":
        """Read the settings from environment variables (see docs/acceptance/agent-runtime.md)."""
        try:
            key = base64.b64decode(env.get("AGENT_EVENT_KEY", ""), validate=True)
        except (binascii.Error, ValueError):
            raise SettingsError("AGENT_EVENT_KEY must be base64") from None
        if len(key) != 32:
            raise SettingsError("AGENT_EVENT_KEY must be 32 random bytes, base64 encoded")
        image = env.get("AGENT_SANDBOX_IMAGE", "")
        if not image:
            raise SettingsError("AGENT_SANDBOX_IMAGE is required")
        root = env.get("AGENT_SANDBOX_ROOT", "")
        if not root or not Path(root).is_absolute():
            raise SettingsError("AGENT_SANDBOX_ROOT must be an absolute path")
        mode = env.get("AGENT_SANDBOX_MODE", "per_command")
        if mode not in ("per_command", "dev_container"):
            raise SettingsError("AGENT_SANDBOX_MODE must be per_command or dev_container")
        if env.get("AGENT_SANDBOX_GIT") == "1" and mode != "dev_container":
            raise SettingsError("AGENT_SANDBOX_GIT needs AGENT_SANDBOX_MODE=dev_container")
        preview_browser_image = env.get("AGENT_PREVIEW_BROWSER_IMAGE", "").strip()
        if preview_browser_image and mode != "dev_container":
            raise SettingsError(
                "AGENT_PREVIEW_BROWSER_IMAGE needs AGENT_SANDBOX_MODE=dev_container"
            )
        browser_image = env.get("AGENT_BROWSER_ACTIONS_IMAGE", "").strip()
        raw_profile = env.get("AGENT_BROWSER_ACTIONS_SECCOMP", "").strip()
        if browser_image and (mode != "dev_container" or not Path(raw_profile).is_absolute()):
            raise SettingsError(
                "Browser actions require dev_container mode and an absolute seccomp profile"
            )
        server_dir = env.get("AGENT_VSCODE_SERVER_DIR", "")
        if server_dir and (mode != "dev_container" or not Path(server_dir).is_absolute()):
            raise SettingsError(
                "AGENT_VSCODE_SERVER_DIR needs AGENT_SANDBOX_MODE=dev_container "
                "and an absolute path"
            )
        local_only = env.get("AGENT_LOCAL_ONLY") == "1"
        model = env.get("AGENT_MODEL", "ollama" if local_only else "gemini")
        if model not in ("gemini", "scripted", "ollama"):
            raise SettingsError("AGENT_MODEL must be gemini, scripted or ollama")
        if local_only and model == "gemini":
            raise SettingsError("AGENT_LOCAL_ONLY allows only ollama or scripted")
        ollama_model = env.get("OLLAMA_MODEL", "").strip()
        if model == "ollama" and (
            not ollama_model or ollama_model.lower().endswith(("-cloud", ":cloud"))
        ):
            raise SettingsError("OLLAMA_MODEL must name an installed local model")
        durable_wakeups = env.get("AGENT_DURABLE_WAKEUPS") == "1"
        default_routing = (
            "local"
            if durable_wakeups and env.get("CODESPY_ENVIRONMENT", "local") == "local"
            else "off"
        )
        workflow_routing = env.get("AGENT_WORKFLOW_ROUTING", default_routing)
        if workflow_routing not in ("local", "off"):
            raise SettingsError("AGENT_WORKFLOW_ROUTING must be local or off")
        gemini = env.get("GEMINI_API_KEY", "") if model == "gemini" else ""
        if model == "gemini":
            if env.get("CODESPY_ENVIRONMENT", "local") == "hosted":
                raise SettingsError(
                    "Gemini is for owner testing only; a hosted deployment must use another model"
                )
            if env.get("CODESPY_LIVE_GEMINI") != "1":
                raise SettingsError(
                    "Gemini receives the conversation and the repository's files; "
                    "set CODESPY_LIVE_GEMINI=1 to allow that"
                )
            if not gemini:
                raise SettingsError("GEMINI_API_KEY is required for AGENT_MODEL=gemini")
        try:
            limits = AgentLimits(
                running_sessions=int(env.get("AGENT_RUNNING_SESSIONS", "3")),
                daily_cost_micros=round(float(env.get("AGENT_DAILY_COST_USD", "50")) * 1_000_000),
            )
            retention = AgentRetention(int(env.get("AGENT_RETENTION_DAYS", "30")))
        except ValueError as error:
            raise SettingsError(f"unusable limit or retention setting: {error}") from None
        models = {
            profile: env[f"GEMINI_MODEL_{profile.upper()}"]
            for profile in ("agent", "fast", "deep")
            if env.get(f"GEMINI_MODEL_{profile.upper()}")
        }
        return cls(
            event_key=SecretStr(env["AGENT_EVENT_KEY"]),
            sandbox_image=image,
            sandbox_root=Path(root),
            model=model,  # type: ignore[arg-type]
            gemini_key=SecretStr(gemini) if gemini else None,
            gemini_models=models,
            limits=limits,
            retention=retention,
            knowledge_graph=env.get("AGENT_KNOWLEDGE_GRAPH") == "1",
            binary_facts=env.get("AGENT_BINARY_FACTS") == "1",
            mcp_evidence=env.get("AGENT_MCP_EVIDENCE") == "1",
            preview_browser_image=preview_browser_image,
            browser_actions_image=browser_image,
            browser_actions_seccomp=Path(raw_profile) if raw_profile else None,
            sandbox_mode=mode,  # type: ignore[arg-type]
            sandbox_git=env.get("AGENT_SANDBOX_GIT") == "1",
            durable_wakeups=durable_wakeups,
            ollama_model=ollama_model,
            local_workflow_routing=workflow_routing == "local",
            model_images=env.get("AGENT_MODEL_IMAGES") == "1" and model == "gemini",
            react_starter_image=env.get("AGENT_REACT_STARTER_IMAGE", "").strip(),
            searxng_url=env.get("AGENT_SEARXNG_URL", "").strip(),
            vscode_server_dir=Path(server_dir) if server_dir else None,
            vscode_server_command=tuple(
                env.get(
                    "AGENT_VSCODE_SERVER_COMMAND", "/opt/vscode-server/bin/code-server-oss"
                ).split()
            ),
        )


@dataclass
class AgentRuntime:
    commands: AgentCommands
    cipher: EventCipher
    scheduler: LocalScheduler | None
    deps: AgentDeps
    retention: RetentionService
    #: How the gateway reaches a session's VS Code server (None without a dev container and server).
    remote_targets: RemoteTargets | None = None
    worker: AgentWorker | None = None

    async def aclose(self) -> None:
        if self.scheduler is not None:
            await self.scheduler.aclose()
        aclose = getattr(self.deps.model, "aclose", None)
        if aclose is not None:
            await aclose()


def build_model(settings: AgentRuntimeSettings) -> AgentModelPort:
    if settings.model == "scripted":
        from app.services.agent.local_runtime import DemoAgentModel

        return DemoAgentModel()
    if settings.model == "ollama":
        from app.adapters.model.ollama_agent import OllamaAgentModel

        return OllamaAgentModel(settings.ollama_model)
    from app.adapters.model.gemini_agent import GeminiAgentModel

    assert settings.gemini_key is not None  # from_env guarantees it
    return GeminiAgentModel(settings.gemini_key, models=settings.gemini_models or None)


def build_agent_runtime(
    settings: AgentRuntimeSettings,
    *,
    api_factory: async_sessionmaker[AsyncSession],
    worker_factory: async_sessionmaker[AsyncSession],
    reader: SourceReaderPort,
    sandbox: SandboxPort | None = None,
    model: AgentModelPort | None = None,
    workflow_classifier: WorkflowClassifier | None = None,
) -> AgentRuntime:
    """The agent over admitted snapshots. ``api_factory`` and ``worker_factory`` are separate
    database roles, as an API process and a worker would use; the commands use the first, the loop
    the second."""
    key = base64.b64decode(settings.event_key.get_secret_value())
    cipher = EventCipher(key)
    log = AgentEventLog(cipher)
    audit = AuditLog()
    limits = LimitService(worker_factory, settings.limits, UsageRecorder())
    if sandbox is None:
        settings.sandbox_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        sandbox_class = (
            DevContainerSandbox if settings.sandbox_mode == "dev_container" else DockerSandbox
        )
        extra: dict[str, object] = {}
        if settings.sandbox_mode == "dev_container":
            extra = {
                "server_dir": settings.vscode_server_dir,
                "server_command": settings.vscode_server_command,
                "git": settings.sandbox_git,
            }
        sandbox = sandbox_class(
            settings.sandbox_root,
            AdmittedSnapshotFiles(worker_factory, reader),
            image=settings.sandbox_image,
            allowed_images=frozenset({settings.sandbox_image}),
            marker=uuid4().hex,
            **extra,  # type: ignore[arg-type]
        )
    journal = AgentJournal(worker_factory, JournalCipher(hashlib.sha256(key + b"journal").digest()))
    approvals = ApprovalService(worker_factory, log, audit)
    workspaces = WorkspaceService(worker_factory, sandbox, image=settings.sandbox_image, log=log)

    async def base_files(row: SessionRow) -> BaseFilesPort | None:
        ref = SnapshotRefV1(
            org_id=row.org_id, repository_id=row.repository_id, snapshot_id=row.snapshot_id
        )
        return AdmittedBaseFiles(worker_factory, reader, ref)

    deps = AgentDeps(
        worker_factory,
        log,
        journal,
        SessionControl(worker_factory, log, "worker-" + uuid4().hex[:8]),
        approvals,
        model or build_model(settings),
        sandbox,
        workspaces,
        base_files=base_files,
        policy=PolicyV1(),
        kill=KillSwitch(worker_factory),
        audit=audit,
        limits=limits,
        knowledge_graph=(
            (lambda ctx, row: BoundGraph(api_factory, ctx, row.repository_id, row.snapshot_id))
            if settings.knowledge_graph
            else None
        ),
        binary_facts=(
            (
                lambda ctx, row: BoundBinaryFacts(
                    api_factory, ctx, row.repository_id, row.snapshot_id
                )
            )
            if settings.binary_facts
            else None
        ),
    )
    deps.local_workflow_routing = settings.local_workflow_routing
    deps.model_images = settings.model_images
    if settings.react_starter_image and isinstance(sandbox, DevContainerSandbox):
        deps.react_builder = DockerReactBuilder(settings.react_starter_image)
    deps.mcp_evidence_factory = api_factory if settings.mcp_evidence else None
    if settings.preview_browser_image and isinstance(sandbox, DevContainerSandbox):
        deps.preview_renderer = DockerPreviewRenderer(settings.preview_browser_image)
        deps.preview_target = sandbox.port_target
    if settings.browser_actions_image and isinstance(sandbox, DevContainerSandbox):
        assert settings.browser_actions_seccomp is not None
        deps.browser_actions = DockerBrowserActions(
            settings.browser_actions_image, settings.browser_actions_seccomp
        )
        deps.preview_target = sandbox.port_target
    if settings.searxng_url:
        deps.research_search = SearxSearch(settings.searxng_url).search
    runner = SessionRunner(deps)
    scheduler = None if settings.durable_wakeups else LocalScheduler(runner)
    commands = AgentCommands(
        api_factory,
        log,
        SessionControl(api_factory, log, "api-" + uuid4().hex[:8]),
        ApprovalService(api_factory, log, audit),
        scheduler,
        workspaces=deps.workspaces,
        checkpoints=runner.checkpoints,
        audit=deps.audit,
        kill=deps.kill,
        limits=deps.limits,
        base_files=deps.base_files,
    )
    return AgentRuntime(
        commands,
        cipher,
        scheduler,
        deps,
        RetentionService(
            worker_factory, settings.retention, limits=deps.limits, journal=deps.journal
        ),
        remote_targets=(
            DevContainerTargets(sandbox, commands.open_workspace)
            if isinstance(sandbox, DevContainerSandbox) and settings.vscode_server_dir
            else None
        ),
        worker=(
            AgentWorker(worker_factory, runner, workflow_classifier=workflow_classifier)
            if settings.durable_wakeups
            else None
        ),
    )
