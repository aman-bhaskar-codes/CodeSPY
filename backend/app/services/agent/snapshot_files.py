"""The files of an admitted snapshot, for the agent's sandbox and its git tools.

Until now the agent only worked on a demo workspace. This reads the real files of a sealed
snapshot through the same verified source reader as the source view: each file's bytes are checked
against the size and hash recorded at admission, and the snapshot is looked up again afterwards so
one that changed or was withdrawn while it was being read is refused. Only files admission found
eligible are used (secrets and keys were excluded then), files over the reader's 2 MiB limit are
left out, and a path the model-safety rules call sensitive is never put in the workspace.
"""

import hashlib
import logging
from collections.abc import AsyncIterator, Mapping
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.contracts.source_view import DEFAULT_SENSITIVE_PATH_PATTERNS
from app.contracts.workspace import SnapshotRefV1
from app.db.transaction import transaction
from app.ports.source_reader import AdmittedSourceReadV1, SourceReaderPort, SourceReaderUnavailable
from app.services.analysis_sources import LocatedSource, locate_source
from app.services.privacy_transform import is_sensitive_path

logger = logging.getLogger(__name__)

MAX_FILE_BYTES = 2_097_152


class AdmittedSnapshotFiles:
    """A ``SnapshotFilesPort`` over sealed, admitted snapshots."""

    def __init__(self, factory: async_sessionmaker[AsyncSession], reader: SourceReaderPort) -> None:
        self.factory, self.reader = factory, reader

    async def _locate(self, ref: SnapshotRefV1) -> LocatedSource:
        async with transaction(self.factory) as s:
            return await locate_source(s, ref.org_id, ref.repository_id, ref.snapshot_id)

    @staticmethod
    def usable(located: LocatedSource) -> list[tuple[UUID, str, str, int]]:
        """(file id, path, sha256, size) of every file that may be placed in a workspace."""
        return [
            (f.file_id, f.path, f.sha256, f.size_bytes)
            for f in located.files
            if f.eligible
            and f.size_bytes <= MAX_FILE_BYTES
            and not is_sensitive_path(f.path, DEFAULT_SENSITIVE_PATH_PATTERNS)
        ]

    async def files(self, ref: SnapshotRefV1) -> AsyncIterator[tuple[str, bytes]]:
        located = await self._locate(ref)
        for file_id, path, sha, size in self.usable(located):
            data = await self.reader.read(
                AdmittedSourceReadV1(
                    org_id=ref.org_id,
                    repository_id=ref.repository_id,
                    snapshot_id=ref.snapshot_id,
                    file_id=file_id,
                    archive=located.archive,
                    path=path,
                    sha256=sha,
                    size_bytes=size,
                    strip_root=located.policy.github_strip_root,
                )
            )
            if len(data) != size or hashlib.sha256(data).hexdigest() != sha:
                raise SourceReaderUnavailable("source_read_rejected")
            yield path, data
        if await self._locate(ref) != located:  # withdrawn or changed while it was being read
            raise SourceReaderUnavailable("source_changed")


class AdmittedBaseFiles:
    """The ``BaseFilesPort`` for one snapshot: what the git tools compare the workspace against."""

    def __init__(
        self,
        factory: async_sessionmaker[AsyncSession],
        reader: SourceReaderPort,
        ref: SnapshotRefV1,
    ) -> None:
        self._files = AdmittedSnapshotFiles(factory, reader)
        self._ref = ref
        self._cache: Mapping[str, str] | None = None

    async def hashes(self) -> Mapping[str, str]:
        if self._cache is None:
            located = await self._files._locate(self._ref)
            self._cache = {path: sha for _, path, sha, _ in self._files.usable(located)}
        return self._cache

    async def read(self, path: str) -> bytes | None:
        located = await self._files._locate(self._ref)
        for file_id, p, sha, size in self._files.usable(located):
            if p == path:
                data = await self._files.reader.read(
                    AdmittedSourceReadV1(
                        org_id=self._ref.org_id,
                        repository_id=self._ref.repository_id,
                        snapshot_id=self._ref.snapshot_id,
                        file_id=file_id,
                        archive=located.archive,
                        path=p,
                        sha256=sha,
                        size_bytes=size,
                        strip_root=located.policy.github_strip_root,
                    )
                )
                if len(data) != size or hashlib.sha256(data).hexdigest() != sha:
                    raise SourceReaderUnavailable("source_read_rejected")
                return data
        return None
