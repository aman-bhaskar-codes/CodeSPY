# ruff: noqa: E501
"""The workspace file system routes (VSC-2): what a VS Code file system provider needs over HTTP.

Paths are workspace-relative and canonical (``.`` is the root). Directories are implied by the files below
them; an empty directory exists as a ``.gitkeep`` placeholder the service writes. ``mtime`` is the time of the
workspace's newest revision, not of the file: the sandbox keeps content hashes, and the hash (``ETag``) is what
detects change.
"""

from typing import Annotated, Literal

from pydantic import Field

from app.domain.scope import Contract

FsPath = Annotated[str, Field(min_length=1, max_length=1024)]
FsHash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
PAGE_ENTRIES = 1000
MAX_FS_FILE_BYTES = 8 * 1024 * 1024  # the sandbox's own per-file limit
KEEP_FILE = ".gitkeep"


class FsStatV1(Contract):
    type: Literal["file", "directory"]
    size: int = Field(ge=0)
    mtime: int = Field(
        ge=0, description="milliseconds since the epoch of the workspace's newest revision"
    )
    hash: FsHash | None
    readonly: bool = False


class FsEntryV1(Contract):
    name: str = Field(min_length=1, max_length=255)
    type: Literal["file", "directory"]
    hash: FsHash | None


class FsDirV1(Contract):
    entries: list[FsEntryV1] = Field(max_length=PAGE_ENTRIES)
    next_cursor: str | None


class FsRevisionV1(Contract):
    revision: int = Field(ge=0)


class FsSavedV1(Contract):
    hash: FsHash
    revision: int = Field(ge=0)


class FsMkdirV1(Contract):
    path: FsPath


class FsDeleteV1(Contract):
    path: FsPath
    recursive: bool = False


class FsMoveV1(Contract):
    """A rename or a copy: ``from`` is a reserved word, so the model names it ``source`` and the JSON ``from``."""

    source: FsPath = Field(alias="from")
    to: FsPath
    overwrite: bool = False

    model_config = Contract.model_config | {"populate_by_name": True}


MAX_SEARCH_RESULTS = 2000
SEARCH_LINE_CHARS = 400


class FsSearchMatchV1(Contract):
    path: FsPath
    line: int = Field(ge=1)
    text: str = Field(max_length=SEARCH_LINE_CHARS)


class FsSearchV1(Contract):
    """Lines that match, in file order. The client finds the match ranges inside each line."""

    matches: list[FsSearchMatchV1] = Field(max_length=MAX_SEARCH_RESULTS)
    truncated: bool = False


MAX_PATHS = 20000


class FsPathsV1(Contract):
    """Every file path in the workspace (placeholders and credential files left out), for Quick Open."""

    paths: list[FsPath] = Field(max_length=MAX_PATHS)
    truncated: bool = False


class FsChangeV1(Contract):
    path: FsPath
    #: ``A`` added, ``M`` modified, ``D`` deleted, against the snapshot the session started from.
    status: Literal["A", "M", "D"]


class FsChangesV1(Contract):
    changes: list[FsChangeV1] = Field(max_length=MAX_PATHS)
    truncated: bool = False
