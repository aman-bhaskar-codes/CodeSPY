# ruff: noqa: E501
"""A person's home folder in dev containers (DE-6): kept between sessions, per person and per organisation.

``root/<org>/<principal>`` on the host is mounted as the container's home. Dotfiles, shell history and the tool caches (pip, npm,
cargo, go modules, maven, gradle, mise) live there. The whole home is capped (default 5 GiB): when it is over, the oldest cache files
go first; what a person wrote themselves is never deleted for them, and while the home is still over after that no new command starts
(the person can free space or reset it). Credentials never belong here: CodeSPY and server tokens live in the container's own memory.

The folder is derived only from the organisation and person ids (UUIDs), so one person's home cannot be named for another.
"""

import contextlib
import os
import shutil
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import IO
from uuid import UUID

GIB = 1024**3
DEFAULT_QUOTA = 5 * GIB
MAX_FILES = 2_000_000  # a walk this long is abandoned and the home counts as over quota
#: Relative to the home: caches that may be evicted, oldest file first. Nothing else is ever evicted.
CACHE_DIRS = (
    ".cache/pip",
    ".npm",
    ".cargo/registry",
    "go/pkg/mod",
    ".m2",
    ".gradle/caches",
    ".local/share/mise",
)


@dataclass(frozen=True)
class HomeUsage:
    size: int
    evicted: int
    over_quota: bool


class HomeStore:
    def __init__(self, root: Path, quota_bytes: int = DEFAULT_QUOTA) -> None:
        self.root = root
        self.quota = quota_bytes
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.root = root.resolve()

    def path(self, org: UUID, principal: UUID) -> Path:
        return self.root / str(org) / str(principal)

    def ensure(self, org: UUID, principal: UUID) -> Path:
        path = self.path(org, principal)
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
        return path

    @staticmethod
    def _files(top: Path):  # type: ignore[no-untyped-def]
        """Regular files below ``top`` as (path, size, mtime); symlinks are never followed."""
        count = 0
        for current, dirs, names in os.walk(top, followlinks=False):
            dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(current, d))]
            for name in names:
                count += 1
                if count > MAX_FILES:
                    raise OverflowError("too many files")
                full = os.path.join(current, name)
                try:
                    st = os.lstat(full)
                except OSError:
                    continue
                if not os.path.isfile(full) or os.path.islink(full):
                    continue
                yield full, st.st_size, st.st_mtime

    def size(self, org: UUID, principal: UUID) -> int:
        try:
            return sum(size for _, size, _ in self._files(self.path(org, principal)))
        except OverflowError:
            return self.quota + 1

    def enforce(self, org: UUID, principal: UUID) -> HomeUsage:
        """Bring the home under the quota by evicting the oldest cache files; say if it is still over."""
        home = self.ensure(org, principal)
        try:
            total = sum(size for _, size, _ in self._files(home))
        except OverflowError:
            return HomeUsage(self.quota + 1, 0, True)
        evicted = 0
        if total > self.quota:
            cache: list[tuple[float, int, str]] = []
            for relative in CACHE_DIRS:
                folder = home / relative
                if folder.is_dir() and not folder.is_symlink():
                    cache += [(m, s, p) for p, s, m in self._files(folder)]
            for _, size, path in sorted(cache):
                if total <= self.quota:
                    break
                with contextlib.suppress(OSError):
                    os.unlink(path)
                    total -= size
                    evicted += size
        return HomeUsage(total, evicted, total > self.quota)

    def reset(self, org: UUID, principal: UUID) -> None:
        """Empty the home (the folder stays). Callers make sure no container is using it."""
        home = self.ensure(org, principal)
        for entry in home.iterdir():
            if entry.is_symlink() or entry.is_file():
                entry.unlink()
            else:
                shutil.rmtree(entry, ignore_errors=True)

    def write_zip(self, org: UUID, principal: UUID, out: IO[bytes]) -> int:
        """A zip of the home's regular files (no symlinks, no special files); returns the number of files."""
        home = self.ensure(org, principal)
        count = 0
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
            for path, _, _ in self._files(home):
                archive.write(path, os.path.relpath(path, home))
                count += 1
        return count
