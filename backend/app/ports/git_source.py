# ruff: noqa: E501
"""Where a session's code comes from as Git (GH-1): the repository and the commit the admitted snapshot was made from.

An import from GitHub is an archive of a commit, with no history. When the repository is known, the session's workspace becomes a real Git working
tree: the history is cloned and the snapshot's commit is what is checked out. A source with ``local_path`` is a repository on this machine (tests and
local trials); one with ``url`` is a remote that needs the network modes and a token broker (GH-2) and is not used yet.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.contracts.workspace import SnapshotRefV1


@dataclass(frozen=True)
class GitSource:
    commit: str
    local_path: Path | None = None
    url: str | None = None


class GitSources(Protocol):
    async def source_for(self, snapshot: SnapshotRefV1) -> GitSource | None:
        """The Git source of an admitted snapshot, or None (an upload, or a source whose repository is not known)."""
        ...
