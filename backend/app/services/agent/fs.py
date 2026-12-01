# ruff: noqa: E501
"""The workspace as a file system for an editor's provider (VSC-2): stat, list, read, write, mkdir, delete, rename, copy.

Everything goes through the same ``WorkspaceService.apply`` as the agent's edits and a user save, so each change is one
revision (author ``user``), recorded with its ``workspace.revision`` event, and a replayed batch changes nothing the
second time. The sandbox keeps files, not directories: a directory exists while a file is below it, and an empty one is
a ``.gitkeep`` placeholder this service writes and hides from listings.

Limits: one sandbox call carries 200 changes, so a directory rename, copy or delete over 200 files runs as several calls
(each atomic, the whole not); directory operations stop at 2,000 files with 413. Overwriting an existing target is a
delete followed by the move or write (a path may appear once per call). Sensitive paths (keys, ``.env``) are refused as
for ``read``.
"""

import re
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, select

from app.contracts.agent_fs import (
    KEEP_FILE,
    MAX_FS_FILE_BYTES,
    MAX_PATHS,
    MAX_SEARCH_RESULTS,
    PAGE_ENTRIES,
    SEARCH_LINE_CHARS,
    FsChangesV1,
    FsChangeV1,
    FsDirV1,
    FsEntryV1,
    FsPathsV1,
    FsSavedV1,
    FsSearchMatchV1,
    FsSearchV1,
    FsStatV1,
)
from app.contracts.workspace import ExecRequestV1, FileChangeV1
from app.db.transaction import transaction
from app.domain.scope import TenantContext
from app.models.workspace_tables import workspace_revisions
from app.ports.sandbox import (
    MAX_CHANGES_PER_CALL,
    PathRejected,
    SandboxError,
    SandboxLimit,
    WorkspaceConflict,
    WorkspaceFileNotFound,
    content_hash,
    normalize_workspace_path,
)
from app.services.agent.files import FileError, FileSaveConflict, WorkspaceFiles
from app.services.agent.tools.text import glob_regex, is_sensitive
from app.services.workspace.service import OpenWorkspace

MAX_TREE_OPERATION_FILES = 2000
SEARCH_SECONDS = 10
MAX_PATTERN = 512
MAX_GLOBS = 20
EMPTY_HASH = content_hash(b"")


@dataclass(frozen=True)
class FsRead:
    data: bytes
    hash: str


def _is_placeholder(path: str, hashes: dict[str, str]) -> bool:
    return path.rsplit("/", 1)[-1] == KEEP_FILE and hashes.get(path) == EMPTY_HASH


def _under(hashes: dict[str, str], directory: str) -> list[str]:
    if directory == ".":
        return sorted(hashes)
    prefix = directory + "/"
    return sorted(p for p in hashes if p.startswith(prefix))


def _is_dir(hashes: dict[str, str], path: str) -> bool:
    return path == "." or any(p.startswith(path + "/") for p in hashes)


def _file_ancestor(hashes: dict[str, str], path: str) -> bool:
    parts = path.split("/")
    return any("/".join(parts[:i]) in hashes for i in range(1, len(parts)))


def _dest_of(file: str, source: str, dest: str) -> str:
    return dest if file == source else dest + file[len(source) :]


def _norm(path: str, *, root: bool = False) -> str:
    try:
        value = normalize_workspace_path(path, allow_root=root)
    except PathRejected:
        raise FileError(422, "path_rejected") from None
    if value != "." and is_sensitive(value):
        raise FileError(403, "sensitive_path")
    return value


class WorkspaceFs:
    def __init__(self, files: WorkspaceFiles) -> None:
        self.files = files

    async def _tree(
        self, ctx: TenantContext, session_id: UUID
    ) -> tuple[OpenWorkspace, dict[str, str]]:
        workspace = await self.files._open(ctx, session_id)
        return workspace, dict(await self.files.workspaces.sandbox.file_hashes(workspace.handle))

    async def _revision_time(self, workspace: OpenWorkspace) -> int:
        async with transaction(self.files.commands.factory) as s:
            stamp = await s.scalar(
                select(func.max(workspace_revisions.c.created_at)).where(
                    workspace_revisions.c.org_id == workspace.ctx.org_id,
                    workspace_revisions.c.workspace_id == workspace.id,
                )
            )
        return int(stamp.timestamp() * 1000) if stamp is not None else 0

    async def _apply(
        self,
        ctx: TenantContext,
        session_id: UUID,
        workspace: OpenWorkspace,
        changes: list[FileChangeV1],
    ) -> int:
        """Apply changes in calls of at most 200; returns the newest revision."""
        if await self.files._restore_holds_lease(ctx, session_id):
            raise FileError(409, "restore_in_progress")
        revision = await self.files.workspaces.head(workspace)
        for start in range(0, len(changes), MAX_CHANGES_PER_CALL):
            chunk = changes[start : start + MAX_CHANGES_PER_CALL]
            try:
                revision = (
                    await self.files.workspaces.apply(workspace, chunk, author="user")
                ).revision
            except WorkspaceConflict as conflict:
                author = await self.files._author_of_last_change(workspace, conflict.path)
                await self.files._record_conflict(ctx, session_id, conflict, author)
                raise FileSaveConflict(
                    conflict.path, conflict.expected, conflict.actual, author
                ) from None
            except PathRejected:
                raise FileError(409, "path_conflict") from None
            except SandboxLimit:
                raise FileError(413, "limit_exceeded") from None
        return revision

    async def _read_bytes(self, workspace: OpenWorkspace, path: str) -> bytes:
        try:
            return await self.files.workspaces.sandbox.read_bytes(workspace.handle, path)
        except (WorkspaceFileNotFound, SandboxError):
            raise FileError(404, "file_not_found") from None

    # -- reads -----------------------------------------------------------------------------

    async def stat(self, ctx: TenantContext, session_id: UUID, path: str) -> FsStatV1:
        value = _norm(path, root=True)
        workspace, hashes = await self._tree(ctx, session_id)
        mtime = await self._revision_time(workspace)
        if value in hashes:
            size = len(await self._read_bytes(workspace, value))
            return FsStatV1(type="file", size=size, mtime=mtime, hash=hashes[value])
        if _is_dir(hashes, value):
            return FsStatV1(type="directory", size=0, mtime=mtime, hash=None)
        raise FileError(404, "file_not_found")

    async def listdir(
        self, ctx: TenantContext, session_id: UUID, path: str, cursor: str | None
    ) -> FsDirV1:
        value = _norm(path, root=True)
        _workspace, hashes = await self._tree(ctx, session_id)
        if value in hashes:
            raise FileError(422, "not_a_directory")
        if not _is_dir(hashes, value):
            raise FileError(404, "file_not_found")
        prefix = "" if value == "." else value + "/"
        children: dict[str, FsEntryV1] = {}
        for full in _under(hashes, value):
            name, _, tail = full[len(prefix) :].partition("/")
            if tail:
                children.setdefault(name, FsEntryV1(name=name, type="directory", hash=None))
            elif not _is_placeholder(full, hashes) and not is_sensitive(full):
                children[name] = FsEntryV1(name=name, type="file", hash=hashes[full])
        names = sorted(n for n in children if cursor is None or n > cursor)
        page = names[:PAGE_ENTRIES]
        more = len(names) > PAGE_ENTRIES
        return FsDirV1(entries=[children[n] for n in page], next_cursor=page[-1] if more else None)

    async def paths(self, ctx: TenantContext, session_id: UUID) -> FsPathsV1:
        _workspace, hashes = await self._tree(ctx, session_id)
        every = [
            p for p in sorted(hashes) if not _is_placeholder(p, hashes) and not is_sensitive(p)
        ]
        return FsPathsV1(paths=every[:MAX_PATHS], truncated=len(every) > MAX_PATHS)

    async def _base(self, ctx: TenantContext, session_id: UUID):  # type: ignore[no-untyped-def]
        row = await self.files.commands._own(ctx, session_id)
        factory = self.files.commands.runner.d.base_files
        base = await factory(row) if factory else None
        if base is None:
            raise FileError(404, "no_base_snapshot")
        return base

    async def changes(self, ctx: TenantContext, session_id: UUID) -> FsChangesV1:
        """What the session has added, modified or deleted against the snapshot it started from."""
        base = await self._base(ctx, session_id)
        _workspace, now = await self._tree(ctx, session_id)
        before = await base.hashes()
        found: list[FsChangeV1] = []
        for p in sorted(set(now) | set(before)):
            if is_sensitive(p) or _is_placeholder(p, now):
                continue
            if p not in before:
                found.append(FsChangeV1(path=p, status="A"))
            elif p not in now:
                found.append(FsChangeV1(path=p, status="D"))
            elif now[p] != before[p]:
                found.append(FsChangeV1(path=p, status="M"))
        return FsChangesV1(changes=found[:MAX_PATHS], truncated=len(found) > MAX_PATHS)

    async def base(self, ctx: TenantContext, session_id: UUID, path: str) -> FsRead:
        """A file as it was in the snapshot the session started from (for the diff's left side)."""
        value = _norm(path)
        base = await self._base(ctx, session_id)
        data = await base.read(value)
        if data is None:
            raise FileError(404, "file_not_found")
        if len(data) > MAX_FS_FILE_BYTES:
            raise FileError(413, "file_too_large")
        return FsRead(data, content_hash(data))

    async def read(self, ctx: TenantContext, session_id: UUID, path: str) -> FsRead:
        value = _norm(path)
        workspace, hashes = await self._tree(ctx, session_id)
        if value not in hashes:
            if _is_dir(hashes, value):
                raise FileError(422, "not_a_file")
            raise FileError(404, "file_not_found")
        data = await self._read_bytes(workspace, value)
        if len(data) > MAX_FS_FILE_BYTES:
            raise FileError(413, "file_too_large")
        return FsRead(data, content_hash(data))

    # -- writes ----------------------------------------------------------------------------

    async def write(
        self,
        ctx: TenantContext,
        session_id: UUID,
        path: str,
        data: bytes,
        *,
        create: bool,
        overwrite: bool,
        if_match: str | None,
    ) -> FsSavedV1:
        value = _norm(path)
        if len(data) > MAX_FS_FILE_BYTES:
            raise FileError(413, "file_too_large")
        workspace, hashes = await self._tree(ctx, session_id)
        if _is_dir(hashes, value):
            raise FileError(409, "is_a_directory")
        if _file_ancestor(hashes, value):
            raise FileError(409, "parent_is_a_file")
        current = hashes.get(value)
        if current is None and not create:
            raise FileError(404, "file_not_found")
        if current is not None and create and not overwrite and if_match is None:
            raise FileError(409, "file_exists")
        if if_match is not None and current != if_match:
            raise FileSaveConflict(
                value, if_match, current, await self.files._author_of_last_change(workspace, value)
            )
        new_hash = content_hash(data)
        if current == new_hash:
            return FsSavedV1(hash=new_hash, revision=await self.files.workspaces.head(workspace))
        revision = await self._apply(
            ctx,
            session_id,
            workspace,
            [FileChangeV1(op="write", path=value, content=data, expected_hash=current)],
        )
        return FsSavedV1(hash=new_hash, revision=revision)

    async def mkdir(self, ctx: TenantContext, session_id: UUID, path: str) -> int:
        value = _norm(path)
        workspace, hashes = await self._tree(ctx, session_id)
        if value in hashes or _is_dir(hashes, value):
            raise FileError(409, "file_exists")
        if _file_ancestor(hashes, value):
            raise FileError(409, "parent_is_a_file")
        return await self._apply(
            ctx,
            session_id,
            workspace,
            [FileChangeV1(op="write", path=f"{value}/{KEEP_FILE}", content=b"")],
        )

    async def delete(self, ctx: TenantContext, session_id: UUID, path: str, recursive: bool) -> int:
        value = _norm(path)
        workspace, hashes = await self._tree(ctx, session_id)
        if value in hashes:
            return await self._apply(
                ctx,
                session_id,
                workspace,
                [FileChangeV1(op="delete", path=value, expected_hash=hashes[value])],
            )
        if not _is_dir(hashes, value):
            raise FileError(404, "file_not_found")
        below = _under(hashes, value)
        if not recursive and any(not _is_placeholder(p, hashes) for p in below):
            raise FileError(409, "directory_not_empty")
        if len(below) > MAX_TREE_OPERATION_FILES:
            raise FileError(413, "limit_exceeded")
        return await self._apply(
            ctx,
            session_id,
            workspace,
            [FileChangeV1(op="delete", path=p, expected_hash=hashes[p]) for p in below],
        )

    @staticmethod
    def _targets(
        hashes: dict[str, str], source: str, dest: str, overwrite: bool
    ) -> tuple[list[str], list[str]]:
        """(source files, existing destination files to remove first) for a rename or copy."""
        if source in hashes:
            sources = [source]
        elif _is_dir(hashes, source):
            sources = _under(hashes, source)
        else:
            raise FileError(404, "file_not_found")
        if dest == source or dest.startswith(source + "/"):
            raise FileError(422, "path_rejected")
        if _file_ancestor(hashes, dest):
            raise FileError(409, "parent_is_a_file")
        if dest in hashes:
            existing = [dest]
        elif _is_dir(hashes, dest):
            existing = _under(hashes, dest)
        else:
            existing = []
        if existing and not overwrite:
            raise FileError(409, "file_exists")
        if len(sources) + len(existing) > MAX_TREE_OPERATION_FILES:
            raise FileError(413, "limit_exceeded")
        if any(is_sensitive(p) for p in sources):
            raise FileError(403, "sensitive_path")
        return sources, existing

    async def _clear(
        self,
        ctx: TenantContext,
        session_id: UUID,
        workspace: OpenWorkspace,
        hashes: dict[str, str],
        existing: list[str],
    ) -> None:
        if existing:
            await self._apply(
                ctx,
                session_id,
                workspace,
                [FileChangeV1(op="delete", path=p, expected_hash=hashes[p]) for p in existing],
            )

    async def rename(
        self, ctx: TenantContext, session_id: UUID, source: str, dest: str, overwrite: bool
    ) -> int:
        src, dst = _norm(source), _norm(dest)
        workspace, hashes = await self._tree(ctx, session_id)
        sources, existing = self._targets(hashes, src, dst, overwrite)
        await self._clear(ctx, session_id, workspace, hashes, existing)
        return await self._apply(
            ctx,
            session_id,
            workspace,
            [
                FileChangeV1(
                    op="move", path=p, expected_hash=hashes[p], move_to=_dest_of(p, src, dst)
                )
                for p in sources
            ],
        )

    async def copy(
        self, ctx: TenantContext, session_id: UUID, source: str, dest: str, overwrite: bool
    ) -> int:
        src, dst = _norm(source), _norm(dest)
        workspace, hashes = await self._tree(ctx, session_id)
        sources, existing = self._targets(hashes, src, dst, overwrite)
        changes = [
            FileChangeV1(
                op="write",
                path=_dest_of(p, src, dst),
                content=await self._read_bytes(workspace, p),
            )
            for p in sources
        ]
        await self._clear(ctx, session_id, workspace, hashes, existing)
        return await self._apply(ctx, session_id, workspace, changes)


def _glob_matchers(patterns: list[str]) -> list[re.Pattern[str]]:
    """VS Code glob semantics, close enough: a pattern with no slash matches at any depth, and one naming a
    folder (or ending in ``/**``) matches everything under it."""
    out: list[re.Pattern[str]] = []
    for raw in patterns[:MAX_GLOBS]:
        pattern = raw.strip().removeprefix("./").rstrip("/")
        if not pattern or len(pattern) > 256:
            continue
        variants = {pattern, pattern + "/**"}
        if "/" not in pattern:
            variants |= {"**/" + pattern, "**/" + pattern + "/**"}
        out.extend(glob_regex(v) for v in variants)
    return out


class WorkspaceSearch:
    """Text search in a session's workspace, run by ``grep`` inside the sandbox (the agent's own grep, with a timeout)."""

    def __init__(self, files: WorkspaceFiles) -> None:
        self.files = files

    async def search(
        self,
        ctx: TenantContext,
        session_id: UUID,
        pattern: str,
        *,
        regex: bool,
        case: bool,
        word: bool,
        include: list[str],
        exclude: list[str],
        limit: int,
    ) -> FsSearchV1:
        if not pattern or len(pattern) > MAX_PATTERN or "\x00" in pattern:
            raise FileError(422, "invalid_pattern")
        limit = max(1, min(limit, MAX_SEARCH_RESULTS))
        workspace = await self.files._open(ctx, session_id)
        argv = ["grep", "-rnIHZ", "--exclude-dir=.git", "-E" if regex else "-F"]
        if not case:
            argv.append("-i")
        if word:
            argv.append("-w")
        argv += ["-e", pattern, "--", "."]
        wanted, unwanted = _glob_matchers(include), _glob_matchers(exclude)
        out: list[str] = []
        err: list[str] = []
        code: int | None = None
        async for chunk in self.files.workspaces.sandbox.exec(
            workspace.handle, ExecRequestV1(argv=tuple(argv), timeout_s=SEARCH_SECONDS)
        ):
            if chunk.kind == "stdout":
                out.append(chunk.text)
            elif chunk.kind == "stderr":
                err.append(chunk.text)
            else:
                code = chunk.exit_code
                if chunk.timed_out:
                    raise FileError(504, "search_timed_out")
        if code not in (0, 1) and not out:
            raise FileError(422, "invalid_pattern")
        matches: list[FsSearchMatchV1] = []
        truncated = False
        for line in "".join(out).split("\n"):
            path, sep, rest = line.partition("\x00")
            digits, colon, text = rest.partition(":")
            if not sep or not colon or not digits.isdigit():
                continue
            path = path.removeprefix("./")
            if (
                is_sensitive(path)
                or (wanted and not any(m.match(path) for m in wanted))
                or any(m.match(path) for m in unwanted)
            ):
                continue
            if len(matches) >= limit:
                truncated = True
                break
            matches.append(
                FsSearchMatchV1(path=path, line=int(digits), text=text[:SEARCH_LINE_CHARS])
            )
        return FsSearchV1(matches=matches, truncated=truncated)
