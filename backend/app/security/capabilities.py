# ruff: noqa: E501
"""What each organisation role may do, and which capability every route needs (SEC-1).

The matrix is the one place that says it. ``ROLE_CAPABILITIES`` maps a role to its capabilities;
``ROUTE_CAPABILITIES`` names the capability each HTTP route (and the terminal WebSocket) needs, or marks
it public or open to any signed-in person. A test walks every route the application serves and fails on
one that is not declared, so a new route cannot ship without somebody deciding who may call it.

Authorization itself stays in the database-backed checks (membership, repository grant, GitHub binding);
this module answers the role part, and ``require`` is what they call.
"""

from collections.abc import Mapping
from enum import StrEnum

from app.domain.errors import ScopeViolation
from app.domain.scope import OrgRole, TenantContext


class Capability(StrEnum):
    REPO_READ = "repo_read"
    REPO_WRITE = "repo_write"
    ANALYSIS_RUN = "analysis_run"
    INVESTIGATION_RUN = "investigation_run"
    MEMORY_REVIEW = "memory_review"
    AGENT_START = "agent_start"
    #: Message, interrupt, cancel, change the mode, restore a checkpoint.
    AGENT_COMMAND = "agent_command"
    AGENT_APPROVE = "agent_approve"
    AGENT_EDIT_FILES = "agent_edit_files"
    AGENT_TERMINAL = "agent_terminal"
    ORG_AUDIT_READ = "org_audit_read"
    ORG_KILL_SWITCH = "org_kill_switch"
    ORG_USAGE_READ = "org_usage_read"
    ORG_POLICY_WRITE = "org_policy_write"
    ORG_MEMBERS_WRITE = "org_members_write"
    ORG_DELETE = "org_delete"


class Access(StrEnum):
    """Routes that need no capability."""

    #: Anyone, signed in or not: health, the API description, sign-in, the signed webhook, the session probe.
    PUBLIC = "public"
    #: Any signed-in person, with nothing scoped to an organisation or a repository.
    AUTHENTICATED = "authenticated"


C = Capability
_VIEWER = frozenset({C.REPO_READ})
_MEMBER = _VIEWER | {
    C.REPO_WRITE,
    C.ANALYSIS_RUN,
    C.INVESTIGATION_RUN,
    C.MEMORY_REVIEW,
    C.AGENT_START,
    C.AGENT_COMMAND,
    C.AGENT_APPROVE,
    C.AGENT_EDIT_FILES,
    C.AGENT_TERMINAL,
}
_ADMIN = _MEMBER | {
    C.ORG_AUDIT_READ,
    C.ORG_KILL_SWITCH,
    C.ORG_USAGE_READ,
    C.ORG_POLICY_WRITE,
    C.ORG_MEMBERS_WRITE,
}
_OWNER = _ADMIN | {C.ORG_DELETE}

ROLE_CAPABILITIES: Mapping[OrgRole, frozenset[Capability]] = {
    OrgRole.VIEWER: frozenset(_VIEWER),
    OrgRole.MEMBER: frozenset(_MEMBER),
    OrgRole.ADMIN: frozenset(_ADMIN),
    OrgRole.OWNER: frozenset(_OWNER),
}


def can(role: OrgRole | str, capability: Capability) -> bool:
    try:
        return capability in ROLE_CAPABILITIES[OrgRole(role)]
    except ValueError:
        return False


def require(subject: TenantContext | OrgRole | str, capability: Capability) -> None:
    """Refuse (as the routes already do, a 404) when the role lacks the capability."""
    role = subject.role if isinstance(subject, TenantContext) else subject
    if not can(role, capability):
        raise ScopeViolation("resource unavailable")


#: (method, path template) -> the capability needed, or how open the route is. WS is the terminal WebSocket.
ROUTE_CAPABILITIES: Mapping[tuple[str, str], Capability | Access] = {
    ("GET", "/api/v1/agent-sessions"): Capability.REPO_READ,
    ("POST", "/api/v1/agent-sessions"): Capability.AGENT_START,
    ("GET", "/api/v1/agent-sessions/{session_id}"): Capability.REPO_READ,
    (
        "POST",
        "/api/v1/agent-sessions/{session_id}/approvals/{approval_id}",
    ): Capability.AGENT_APPROVE,
    ("POST", "/api/v1/agent-sessions/{session_id}/cancel"): Capability.AGENT_COMMAND,
    (
        "POST",
        "/api/v1/agent-sessions/{session_id}/checkpoints/{checkpoint_id}/restore",
    ): Capability.AGENT_COMMAND,
    ("GET", "/api/v1/agent-sessions/{session_id}/events"): Capability.REPO_READ,
    ("GET", "/api/v1/agent-sessions/{session_id}/files"): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/agent-sessions/{session_id}/tool-calls/{call_id}/frames",
    ): Capability.REPO_READ,
    ("POST", "/api/v1/agent-sessions/{session_id}/take-over"): Capability.AGENT_COMMAND,
    ("PUT", "/api/v1/agent-sessions/{session_id}/files"): Capability.AGENT_EDIT_FILES,
    ("GET", "/api/v1/agent-sessions/{session_id}/fs/stat"): Capability.REPO_READ,
    ("GET", "/api/v1/agent-sessions/{session_id}/fs/dir"): Capability.REPO_READ,
    ("GET", "/api/v1/agent-sessions/{session_id}/fs/search"): Capability.REPO_READ,
    ("GET", "/api/v1/agent-sessions/{session_id}/fs/files"): Capability.REPO_READ,
    ("GET", "/api/v1/agent-sessions/{session_id}/fs/changes"): Capability.REPO_READ,
    ("GET", "/api/v1/agent-sessions/{session_id}/fs/base"): Capability.REPO_READ,
    ("GET", "/api/v1/agent-sessions/{session_id}/fs/file"): Capability.REPO_READ,
    ("PUT", "/api/v1/agent-sessions/{session_id}/fs/file"): Capability.AGENT_EDIT_FILES,
    ("POST", "/api/v1/agent-sessions/{session_id}/fs/mkdir"): Capability.AGENT_EDIT_FILES,
    ("POST", "/api/v1/agent-sessions/{session_id}/fs/delete"): Capability.AGENT_EDIT_FILES,
    ("POST", "/api/v1/agent-sessions/{session_id}/fs/rename"): Capability.AGENT_EDIT_FILES,
    ("POST", "/api/v1/agent-sessions/{session_id}/fs/copy"): Capability.AGENT_EDIT_FILES,
    ("POST", "/api/v1/agent-sessions/{session_id}/interrupt"): Capability.AGENT_COMMAND,
    ("POST", "/api/v1/agent-sessions/{session_id}/messages"): Capability.AGENT_COMMAND,
    ("POST", "/api/v1/agent-sessions/{session_id}/mode"): Capability.AGENT_COMMAND,
    ("POST", "/api/v1/agent-sessions/{session_id}/patches/{patch_id}"): Capability.AGENT_APPROVE,
    ("GET", "/api/v1/agent-sessions/{session_id}/state"): Capability.REPO_READ,
    ("GET", "/api/v1/agent-sessions/{session_id}/stream"): Capability.REPO_READ,
    ("WS", "/api/v1/agent-sessions/{session_id}/terminal"): Capability.AGENT_TERMINAL,
    ("GET", "/api/v1/agent-sessions/{session_id}/remote-status"): Capability.AGENT_TERMINAL,
    ("GET", "/api/v1/orgs/{org_id}/me/home"): Capability.AGENT_TERMINAL,
    ("POST", "/api/v1/orgs/{org_id}/me/home/reset"): Capability.AGENT_TERMINAL,
    ("GET", "/api/v1/orgs/{org_id}/me/home/download"): Capability.AGENT_TERMINAL,
    (
        "POST",
        "/api/v1/agent-sessions/{session_id}/ports/{port}/preview-link",
    ): Capability.AGENT_TERMINAL,
    ("GET", "/api/v1/agent-sessions/{session_id}/network"): Capability.AGENT_TERMINAL,
    ("PUT", "/api/v1/agent-sessions/{session_id}/network"): Capability.AGENT_TERMINAL,
    ("GET", "/api/v1/agent-sessions/{session_id}/ports/{port}/open"): Capability.AGENT_TERMINAL,
    (
        "GET",
        "/api/v1/agent-sessions/{session_id}/ports/{port}/open/{rest:path}",
    ): Capability.AGENT_TERMINAL,
    ("GET", "/api/v1/agent-sessions/{session_id}/processes"): Capability.AGENT_TERMINAL,
    ("POST", "/api/v1/agent-sessions/{session_id}/processes/{pid}/kill"): Capability.AGENT_TERMINAL,
    (
        "GET",
        "/api/v1/agent-sessions/{session_id}/remote/{version}/{path:path}",
    ): Capability.AGENT_TERMINAL,
    (
        "POST",
        "/api/v1/agent-sessions/{session_id}/remote/{version}/{path:path}",
    ): Capability.AGENT_TERMINAL,
    (
        "WS",
        "/api/v1/agent-sessions/{session_id}/remote/{version}/{path:path}",
    ): Capability.AGENT_TERMINAL,
    ("GET", "/api/v1/architecture-report-templates"): Access.AUTHENTICATED,
    ("GET", "/api/v1/auth/github/callback"): Access.PUBLIC,
    ("GET", "/api/v1/auth/github/start"): Access.PUBLIC,
    ("POST", "/api/v1/github-imports"): Access.AUTHENTICATED,
    ("GET", "/api/v1/jobs/{job_id}"): Capability.REPO_READ,
    ("POST", "/api/v1/jobs/{job_id}/cancel"): Capability.ANALYSIS_RUN,
    ("GET", "/api/v1/jobs/{job_id}/events"): Capability.REPO_READ,
    ("POST", "/api/v1/jobs/{job_id}/retry"): Capability.ANALYSIS_RUN,
    ("POST", "/api/v1/logout"): Access.AUTHENTICATED,
    ("GET", "/api/v1/me/keybindings"): Access.AUTHENTICATED,
    ("PUT", "/api/v1/me/keybindings"): Access.AUTHENTICATED,
    ("GET", "/api/v1/me/settings"): Access.AUTHENTICATED,
    ("PUT", "/api/v1/me/settings"): Access.AUTHENTICATED,
    ("GET", "/api/v1/me/usage"): Access.AUTHENTICATED,
    ("GET", "/api/v1/orgs/{org_id}/agent-audit"): Capability.ORG_AUDIT_READ,
    ("GET", "/api/v1/orgs/{org_id}/agent-audit/verify"): Capability.ORG_AUDIT_READ,
    ("GET", "/api/v1/orgs/{org_id}/agent-kill-switch"): Capability.ORG_KILL_SWITCH,
    ("PUT", "/api/v1/orgs/{org_id}/agent-kill-switch"): Capability.ORG_KILL_SWITCH,
    ("GET", "/api/v1/orgs/{org_id}/usage"): Capability.ORG_USAGE_READ,
    ("GET", "/api/v1/repositories"): Access.AUTHENTICATED,
    ("POST", "/api/v1/repositories"): Access.AUTHENTICATED,
    ("POST", "/api/v1/repositories/{repository_id}/analyses"): Capability.ANALYSIS_RUN,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/analyses/{run_id}/evidence/{evidence_id}",
    ): Capability.REPO_READ,
    ("GET", "/api/v1/repositories/{repository_id}/analyses/{run_id}/export"): Capability.REPO_READ,
    ("GET", "/api/v1/repositories/{repository_id}/analyses/{run_id}/graph"): Capability.REPO_READ,
    ("GET", "/api/v1/repositories/{repository_id}/analyses/{run_id}/report"): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/analyses/{run_id}/report/{section}",
    ): Capability.REPO_READ,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/analyses/{run_id}/traversal",
    ): Capability.REPO_READ,
    ("POST", "/api/v1/repositories/{repository_id}/ast-facts"): Capability.ANALYSIS_RUN,
    ("POST", "/api/v1/repositories/{repository_id}/binary-facts"): Capability.ANALYSIS_RUN,
    ("POST", "/api/v1/repositories/{repository_id}/github-acquisitions"): Capability.REPO_WRITE,
    ("POST", "/api/v1/repositories/{repository_id}/github-binding"): Capability.REPO_WRITE,
    ("GET", "/api/v1/repositories/{repository_id}/investigations"): Capability.REPO_READ,
    ("POST", "/api/v1/repositories/{repository_id}/investigations"): Capability.INVESTIGATION_RUN,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/investigations/{investigation_id}",
    ): Capability.REPO_READ,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/investigations/{investigation_id}/cancel",
    ): Capability.INVESTIGATION_RUN,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/investigations/{investigation_id}/events",
    ): Capability.REPO_READ,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/investigations/{investigation_id}/execute",
    ): Capability.INVESTIGATION_RUN,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/investigations/{investigation_id}/feedback",
    ): Capability.INVESTIGATION_RUN,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/investigations/{investigation_id}/resume",
    ): Capability.INVESTIGATION_RUN,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/investigations/{investigation_id}/retry",
    ): Capability.INVESTIGATION_RUN,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/investigations/{investigation_id}/stream",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/memories/{memory_id}/history",
    ): Capability.REPO_READ,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/memories/{memory_id}/reviews",
    ): Capability.MEMORY_REVIEW,
    ("GET", "/api/v1/repositories/{repository_id}/memory-review"): Capability.REPO_READ,
    ("GET", "/api/v1/repositories/{repository_id}/metadata"): Capability.REPO_READ,
    ("GET", "/api/v1/repositories/{repository_id}/models"): Capability.REPO_READ,
    ("POST", "/api/v1/repositories/{repository_id}/scans"): Capability.ANALYSIS_RUN,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/architecture-reports",
    ): Capability.ANALYSIS_RUN,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/architecture-reports/latest",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/architecture-reports/prepare",
    ): Capability.REPO_READ,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/architecture-reports/prepare",
    ): Capability.ANALYSIS_RUN,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/architecture-reports/{report_id}",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/architecture-reports/{report_id}/graph",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/architecture-reports/{report_id}/blueprint",
    ): Capability.REPO_READ,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/architecture-reports/{report_id}/blueprint/verify-quote",
    ): Capability.REPO_READ,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/architecture-reports/{report_id}/blueprint/verify-claim",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/binary-facts/files/{file_id}/bytes",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/architecture-reports/{report_id}/markdown",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/architecture-reports/{report_id}/narrative",
    ): Capability.REPO_READ,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/architecture-reports/{report_id}/rule-check",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/architecture-reports/{report_id}/sections/{name}",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/ast-facts",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/ast-facts/config",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/ast-facts/files",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/ast-facts/files/{file_id}",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/ast-facts/models",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/ast-facts/routes",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/binary-facts",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/binary-facts/files",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/binary-facts/files/{file_id}",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/binary-facts/files/{file_id}/{part}",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/binary-facts/report",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/binary-facts/report/markdown",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/bundle-facts",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/bundle-facts/files/{file_id}",
    ): Capability.REPO_READ,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/context/assemble",
    ): Capability.REPO_READ,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/context/preview",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/embed-jobs/{job_id}",
    ): Capability.REPO_READ,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/embed-jobs/{job_id}/cancel",
    ): Capability.ANALYSIS_RUN,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/files/{file_id}/source-view",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/findings/{finding_id}",
    ): Capability.REPO_READ,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/findings/{finding_id}/trace",
    ): Capability.REPO_READ,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/findings/{finding_id}/triage",
    ): Capability.REPO_WRITE,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/findings/{finding_id}/triage/history",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/index-jobs/{job_id}",
    ): Capability.REPO_READ,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/index-jobs/{job_id}/cancel",
    ): Capability.ANALYSIS_RUN,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/index-jobs/{job_id}/retry",
    ): Capability.ANALYSIS_RUN,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/indexes",
    ): Capability.REPO_READ,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/indexes",
    ): Capability.ANALYSIS_RUN,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/indexes/{chunk_set_id}/dense",
    ): Capability.ANALYSIS_RUN,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/memories",
    ): Capability.REPO_READ,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/memories",
    ): Capability.MEMORY_REVIEW,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/scan-configuration",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/scan-jobs/{job_id}",
    ): Capability.REPO_READ,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/scan-jobs/{job_id}/cancel",
    ): Capability.ANALYSIS_RUN,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/scan-jobs/{job_id}/retry",
    ): Capability.ANALYSIS_RUN,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/scans",
    ): Capability.ANALYSIS_RUN,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/scans/{run_id}/findings",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/scans/{run_id}/summary",
    ): Capability.REPO_READ,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/search/dense",
    ): Capability.REPO_READ,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/search/exact",
    ): Capability.REPO_READ,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/search/hybrid",
    ): Capability.REPO_READ,
    (
        "POST",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/search/lexical",
    ): Capability.REPO_READ,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/structural-report",
    ): Capability.REPO_READ,
    ("POST", "/api/v1/repositories/{repository_id}/uploads"): Capability.REPO_WRITE,
    ("GET", "/api/v1/session"): Access.PUBLIC,
    ("POST", "/api/v1/session/logout"): Access.AUTHENTICATED,
    ("GET", "/api/v1/snapshots/{snapshot_id}/inventory"): Capability.REPO_READ,
    ("DELETE", "/api/v1/submissions/{submission_id}"): Capability.REPO_WRITE,
    ("GET", "/api/v1/submissions/{submission_id}"): Capability.REPO_READ,
    ("POST", "/api/v1/submissions/{submission_id}/cancel"): Capability.REPO_WRITE,
    ("PUT", "/api/v1/submissions/{submission_id}/content"): Capability.REPO_WRITE,
    ("GET", "/api/v1/uploads/{submission_id}"): Capability.REPO_READ,
    ("PUT", "/api/v1/uploads/{submission_id}/content"): Capability.REPO_WRITE,
    ("POST", "/api/v1/webhooks/github"): Access.PUBLIC,
    ("GET", "/docs"): Access.PUBLIC,
    ("GET", "/docs/oauth2-redirect"): Access.PUBLIC,
    ("GET", "/health/live"): Access.PUBLIC,
    ("GET", "/health/ready"): Access.PUBLIC,
    ("GET", "/openapi.json"): Access.PUBLIC,
    ("GET", "/redoc"): Access.PUBLIC,
    (
        "GET",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/graph/{operation}",
    ): Capability.REPO_READ,
}
