"""Session and command contracts for the agent API (AEP/1, section 5)."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from app.contracts.agent_events import ContextChip, Mode, SessionLimits, SessionStatus
from app.domain.scope import Contract

DEFAULT_MAX_STEPS = 60
DEFAULT_MAX_TOOL_CALLS = 150
DEFAULT_COST_MICROS_LIMIT = 5_000_000  # USD 5 per session, owner-tunable

ProfileName = Literal["agent", "fast", "deep"]
DEFAULT_MODEL_PROFILE: ProfileName = "agent"


class AgentSessionCreateRequestV1(Contract):
    repository_id: UUID
    snapshot_id: UUID
    mode: Mode = "plan"
    model_profile: ProfileName = DEFAULT_MODEL_PROFILE


class AgentSessionV1(Contract):
    id: UUID
    repository_id: UUID
    snapshot_id: UUID
    mode: Mode
    status: SessionStatus
    model_profile: ProfileName
    last_seq: int = Field(ge=0)
    created_at: str
    #: "Agent drives": the person handed the session to the agent.
    take_over: bool = False


class AgentTakeOverRequestV1(Contract):
    enabled: bool


class AgentSessionWaitingV1(Contract):
    """What a session waiting for the person is waiting on, in words and with its risk."""

    approval_id: Annotated[str, Field(max_length=128)]
    kind: Literal["tool_call", "patch", "plan", "publish"]
    title: Annotated[str, Field(max_length=120)]
    detail: Annotated[str, Field(max_length=2048)] = ""
    #: The tool's risk for a tool call; the manager decides inline only when it is low.
    risk: Literal["low", "medium", "high"] | None = None


class AgentSessionSummaryV1(Contract):
    id: UUID
    status: SessionStatus
    mode: Mode
    title: str
    updated_at: str
    cost_micros_settled: int = Field(ge=0)
    repository_id: UUID
    snapshot_id: UUID
    #: The start of the agent's latest reply, so a list shows where each session stands.
    last_message: Annotated[str, Field(max_length=200)] = ""
    waiting: AgentSessionWaitingV1 | None = None


class AgentSessionListV1(Contract):
    items: tuple[AgentSessionSummaryV1, ...]


class BlueprintSelectionV1(Contract):
    report_id: UUID
    section: Annotated[str, Field(min_length=1, max_length=64)]
    statement_index: Annotated[int, Field(ge=0, lt=8)]


class AgentMessageRequestV1(Contract):
    text: Annotated[str, Field(min_length=1, max_length=32768)]
    context: tuple[ContextChip, ...] = Field(default=(), max_length=50)
    queue: bool = False
    blueprint: BlueprintSelectionV1 | None = None


class AgentApprovalDecisionV1(Contract):
    decision: Literal["approved", "rejected"]
    scope: Literal["once", "session_rule"] = "once"
    rule: Annotated[str, Field(max_length=256)] | None = None


class AgentPatchDecisionV1(Contract):
    decision: Literal["apply", "reject"]
    hunks: tuple[Annotated[str, Field(max_length=128)], ...] | None = Field(
        default=None, max_length=1000
    )


class AgentModeRequestV1(Contract):
    mode: Mode


class AgentRestoreRequestV1(Contract):
    restore: Literal["files", "conversation", "both"] = "both"


class AgentFilePutV1(Contract):
    """A user save. ``base_hash`` is the hash the editor read; ``None`` creates the file.

    The size cap is on the encoded bytes and checked by the service (413), not by characters here.
    """

    path: Annotated[str, Field(min_length=1, max_length=1024)]
    base_hash: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None
    content: str


class AgentToolSummaryV1(Contract):
    tool_call_id: str
    tool: str
    status: Literal[
        "proposed",
        "running",
        "ok",
        "partial",
        "unavailable",
        "denied",
        "invalid",
        "timed_out",
        "outcome_unknown",
    ]
    summary: str = ""


class AgentMessageViewV1(Contract):
    message_id: str
    role: Literal["user", "assistant"]
    text: str
    completed: bool


class AgentApprovalViewV1(Contract):
    approval_id: str
    subject_kind: str
    subject_ref: str
    status: Literal["pending", "approved", "rejected", "expired"]


class AgentStateV1(Contract):
    """A compacted fold of the event log. ``as_of_seq`` is the last event the snapshot includes."""

    session_id: UUID
    as_of_seq: int = Field(ge=0)
    status: SessionStatus = "idle"
    mode: Mode = "plan"
    turn: int = Field(default=0, ge=0)
    limits: SessionLimits | None = None
    messages: tuple[AgentMessageViewV1, ...] = ()
    tools: tuple[AgentToolSummaryV1, ...] = ()
    approvals: tuple[AgentApprovalViewV1, ...] = ()
    checkpoints: tuple[str, ...] = ()
    last_error_code: str | None = None


class AgentFileV1(Contract):
    """A workspace file as ``GET .../files`` answers: UTF-8 text, its hash, the head revision."""

    path: str
    content: str
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    size: int = Field(ge=0)
    revision: int = Field(ge=0)


class AgentFileSavedV1(Contract):
    path: str
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    revision: int = Field(ge=0)


class AgentKillSwitchRequestV1(Contract):
    """Engage or release the organisation's kill switch."""

    engaged: bool
    reason: Annotated[str, Field(max_length=500)] = ""
