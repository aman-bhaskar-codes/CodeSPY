"""A person reading and editing the files of their session's workspace.

Reads and writes go through the same ``WorkspaceService`` the agent's edit tools use, so a user save
is one revision (author ``user``) recorded in the same transaction as its ``workspace.revision``
event. The agent may be running: that is the point of the content-hash check. A save names the hash
of the file it was based on (``None`` to create); if the file is no longer that, the save is refused
as a conflict and nothing is written. The sandbox decides a race between a save and an agent edit,
so exactly one of two simultaneous edits to the same base wins and the other conflicts.
"""

import hashlib
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlalchemy import func, select

from app.contracts.workspace import FileChangeV1
from app.db.transaction import transaction
from app.domain.errors import DuplicateConflict, InvalidTransition
from app.domain.scope import TenantContext
from app.models.agent_tables import agent_sessions
from app.models.workspace_tables import workspace_revisions
from app.ports.sandbox import (
    PathRejected,
    SandboxError,
    WorkspaceConflict,
    WorkspaceFileNotFound,
    content_hash,
    normalize_workspace_path,
)
from app.services.agent.commands import ACCEPTS_MESSAGES, AgentCommands
from app.services.agent.control import FINISHED
from app.services.agent.tools.text import is_sensitive
from app.services.workspace.service import OpenWorkspace

MAX_FILE_BYTES = 1024 * 1024
ABSENT = "0" * 64  # stands for "no file" where the event protocol wants a hash
REVISION_SCAN = 500


class FileError(Exception):
    """A refusal with the HTTP status and stable code the route answers with."""

    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status, self.code = status, code


@dataclass(frozen=True)
class FileView:
    path: str
    content: str
    sha256: str
    size: int
    revision: int


@dataclass(frozen=True)
class FileSaved:
    path: str
    sha256: str
    revision: int


class FileSaveConflict(Exception):  # noqa: N818
    def __init__(
        self,
        path: str,
        expected: str | None,
        actual: str | None,
        author: Literal["agent", "user"],
    ) -> None:
        super().__init__(path)
        self.path, self.expected, self.actual, self.author = path, expected, actual, author


class WorkspaceFiles:
    def __init__(self, commands: AgentCommands) -> None:
        self.commands = commands
        self.workspaces = commands.runner.d.workspaces

    async def _open(self, ctx: TenantContext, session_id: UUID) -> OpenWorkspace:
        row = await self.commands._own(ctx, session_id)
        if row.status in FINISHED:
            raise InvalidTransition("this session has ended")
        return await self.workspaces.open(ctx, session_id, row.repository_id, row.snapshot_id)

    @staticmethod
    def _path(path: str) -> str:
        try:
            normalized = normalize_workspace_path(path)
        except PathRejected:
            raise FileError(422, "path_rejected") from None
        if is_sensitive(normalized):
            raise FileError(403, "sensitive_path")
        return normalized

    async def read(self, ctx: TenantContext, session_id: UUID, path: str) -> FileView:
        normalized = self._path(path)
        workspace = await self._open(ctx, session_id)
        try:
            raw = await self.workspaces.sandbox.read_bytes(workspace.handle, normalized)
        except WorkspaceFileNotFound:
            raise FileError(404, "file_not_found") from None
        except PathRejected:
            raise FileError(422, "path_rejected") from None
        except SandboxError:
            raise FileError(415, "not_text") from None  # e.g. a directory or a special file
        if len(raw) > MAX_FILE_BYTES:
            raise FileError(413, "file_too_large")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise FileError(415, "not_text") from None
        if "\x00" in text:
            raise FileError(415, "not_text")
        return FileView(
            normalized, text, content_hash(raw), len(raw), await self.workspaces.head(workspace)
        )

    async def _restore_holds_lease(self, ctx: TenantContext, session_id: UUID) -> bool:
        """True while a command (a restore, an interrupt) holds the lease between turns.

        The agent loop holds the lease too, but only while the session is running; between turns
        (idle or interrupted) a held lease can only be one of the commands, which must not have the
        files change under them.
        """
        async with transaction(self.commands.factory) as s:
            held = await s.scalar(
                select(agent_sessions.c.lease_until > func.clock_timestamp()).where(
                    agent_sessions.c.org_id == ctx.org_id, agent_sessions.c.id == session_id
                )
            )
            status = await s.scalar(
                select(agent_sessions.c.status).where(
                    agent_sessions.c.org_id == ctx.org_id, agent_sessions.c.id == session_id
                )
            )
        return bool(held) and status in ACCEPTS_MESSAGES

    async def write(
        self,
        ctx: TenantContext,
        session_id: UUID,
        path: str,
        content: str,
        base_hash: str | None,
    ) -> FileSaved:
        """Save ``content`` over the file whose hash is ``base_hash`` (``None``: create it)."""
        normalized = self._path(path)
        data = content.encode("utf-8")
        if len(data) > MAX_FILE_BYTES:
            raise FileError(413, "file_too_large")
        if "\x00" in content:
            raise FileError(422, "not_text")
        workspace = await self._open(ctx, session_id)
        if await self._restore_holds_lease(ctx, session_id):
            raise FileError(409, "restore_in_progress")
        new_hash = content_hash(data)
        if (await self.workspaces.sandbox.file_hashes(workspace.handle)).get(
            normalized
        ) == new_hash:
            return FileSaved(normalized, new_hash, await self.workspaces.head(workspace))
        change = FileChangeV1(op="write", path=normalized, content=data, expected_hash=base_hash)
        try:
            applied = await self.workspaces.apply(workspace, [change], author="user")
        except WorkspaceConflict as conflict:
            author = await self._author_of_last_change(workspace, normalized)
            await self._record_conflict(ctx, session_id, conflict, author)
            raise FileSaveConflict(normalized, conflict.expected, conflict.actual, author) from None
        except PathRejected:
            raise FileError(422, "path_rejected") from None  # e.g. the path is a directory
        return FileSaved(normalized, new_hash, applied.revision)

    async def _author_of_last_change(
        self, workspace: OpenWorkspace, path: str
    ) -> Literal["agent", "user"]:
        """``agent`` if the newest revision touching the path was not a user save, else ``user``.

        A path no revision of this session touched (its content came with the snapshot, or the
        caller named a hash it never had) is reported as ``user``: the agent is blamed only for
        changes it is on record as having made.
        """
        async with transaction(self.commands.factory) as s:
            rows = (
                await s.execute(
                    select(workspace_revisions.c.author, workspace_revisions.c.changes_json)
                    .where(
                        workspace_revisions.c.org_id == workspace.ctx.org_id,
                        workspace_revisions.c.workspace_id == workspace.id,
                    )
                    .order_by(workspace_revisions.c.revision.desc())
                    .limit(REVISION_SCAN)
                )
            ).all()
        for row in rows:
            if any(path in (e.get("path"), e.get("move_to")) for e in row.changes_json):
                return "user" if row.author == "user" else "agent"
        return "user"

    async def _record_conflict(
        self,
        ctx: TenantContext,
        session_id: UUID,
        conflict: WorkspaceConflict,
        author: Literal["agent", "user"],
    ) -> None:
        expected, actual = conflict.expected or ABSENT, conflict.actual or ABSENT
        key = hashlib.sha256(f"{conflict.path}\x1f{expected}\x1f{actual}".encode()).hexdigest()
        try:
            async with transaction(self.commands.factory) as s:
                await self.commands.log.append(
                    s,
                    ctx.org_id,
                    session_id,
                    "workspace.conflict",
                    {
                        "path": conflict.path,
                        "expected_hash": expected,
                        "actual_hash": actual,
                        "author_of_actual": author,
                    },
                    event_key=f"workspace.conflict.{key[:32]}",
                )
        except DuplicateConflict:
            pass  # the same conflict was recorded before, with another author on record
