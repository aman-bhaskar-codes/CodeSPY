# ruff: noqa: E501
"""Audit entries for the sensitive actions a person takes through the API (SEC-0 finding S-4).

After a request to one of the audited routes succeeds, one entry goes into the organisation's tamper-evident audit
trail: what happened, to which resource, and who did it. Bodies, file names and query text are never recorded. The
entry is written just after the action, in its own transaction; if that write fails the failure is logged and the
person's request still succeeds, so an audit outage cannot block work (the gap is the reason the trail is also
chained and verifiable).
"""

import logging
from uuid import UUID

from app.db.transaction import transaction
from app.logging_safe import describe
from app.models.phase2_tables import PHASE2_TABLES
from app.models.tables import memberships, repositories
from app.services.agent.audit import AuditLog
from fastapi import Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

logger = logging.getLogger(__name__)

#: (method, route template) -> audit kind and the path parameter that names the resource.
AUDITED: dict[tuple[str, str], tuple[str, str | None]] = {
    ("POST", "/api/v1/repositories"): ("repository.created", None),
    ("POST", "/api/v1/repositories/{repository_id}/github-binding"): (
        "repository.github_bound",
        "repository_id",
    ),
    ("POST", "/api/v1/repositories/{repository_id}/github-acquisitions"): (
        "source.github_requested",
        "repository_id",
    ),
    ("POST", "/api/v1/github-imports"): ("source.github_imported", None),
    ("POST", "/api/v1/repositories/{repository_id}/uploads"): (
        "source.upload_reserved",
        "repository_id",
    ),
    ("DELETE", "/api/v1/submissions/{submission_id}"): ("source.deleted", "submission_id"),
    (
        "POST",
        "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/findings/{finding_id}/triage",
    ): ("finding.triaged", "finding_id"),
    ("POST", "/api/v1/repositories/{repository_id}/snapshots/{snapshot_id}/memories"): (
        "memory.recorded",
        "snapshot_id",
    ),
    ("POST", "/api/v1/repositories/{repository_id}/memories/{memory_id}/reviews"): (
        "memory.reviewed",
        "memory_id",
    ),
}


async def _org(
    factory: async_sessionmaker[AsyncSession], params: dict[str, str], principal: UUID
) -> UUID | None:
    async with transaction(factory) as s:
        if "org_id" in params:
            return UUID(params["org_id"])
        if "repository_id" in params:
            return await s.scalar(
                select(repositories.c.org_id).where(
                    repositories.c.id == UUID(params["repository_id"])
                )
            )
        if "submission_id" in params:
            table = PHASE2_TABLES["source_submissions"]
            return await s.scalar(
                select(table.c.org_id).where(table.c.id == UUID(params["submission_id"]))
            )
        return await s.scalar(
            select(memberships.c.org_id)
            .where(
                memberships.c.principal_id == principal, memberships.c.role.in_(["owner", "admin"])
            )
            .order_by(memberships.c.created_at, memberships.c.org_id)
            .limit(1)
        )


async def record(
    factory: async_sessionmaker[AsyncSession], audit: AuditLog, request: Request, response: Response
) -> None:
    """Write the audit entry for a finished request, if it was an audited action that succeeded."""
    route = request.scope.get("route")
    template = getattr(route, "path", None)
    entry = AUDITED.get((request.method, template or ""))
    principal = getattr(request.state, "principal_id", None)
    if entry is None or response.status_code >= 400 or principal is None:
        return
    kind, subject_param = entry
    params = {k: str(v) for k, v in request.path_params.items()}
    try:
        org = await _org(factory, params, principal)
        if org is None:
            return
        async with transaction(factory) as s:
            await audit.append(
                s,
                org,
                kind,
                (params.get(subject_param, "") if subject_param else "")[:200] or kind,
                {"method": request.method, "route": template, "status": response.status_code},
                principal_id=principal,
            )
    except Exception as error:
        logger.error("audit entry for %s could not be written: %s", kind, describe(error))
