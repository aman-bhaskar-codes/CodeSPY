"""Static facts about a JavaScript bundle (ADR 0017, R8).

A bundle is read as bytes, so every fact cites a ``ByteRegionV1``. Nothing here carries script text:
only names the extractor chose (bundler, capability hints, host names, source-map file lists).
"""

from typing import Literal
from uuid import UUID

from pydantic import Field

from app.contracts.byte_region import ByteRegionV1
from app.contracts.structure import Hash
from app.domain.canonical_json import semantic_digest
from app.domain.scope import Contract

Bundler = Literal["webpack", "vite", "parcel", "browserify", "esbuild", "rollup", "unknown"]
Capability = Literal[
    "dynamic_eval",
    "network_fetch",
    "websocket",
    "browser_storage",
    "electron_ipc",
    "node_process",
    "crypto",
    "webassembly",
]
MAX_HOSTS = 200
MAX_SOURCES = 2000


class SourceMapV1(Contract):
    """Where the map is. An external map is only named, never fetched."""

    kind: Literal["none", "external", "inline"]
    reference: str | None = Field(default=None, max_length=256)
    version: int | None = Field(default=None, ge=0, le=100)
    sources: tuple[str, ...] = Field(default=(), max_length=MAX_SOURCES)
    has_sources_content: bool = False
    region: ByteRegionV1 | None = None


class CapabilityHintV1(Contract):
    """A hint from a token in the code, not proof the capability is reachable."""

    name: Capability
    count: int = Field(ge=1)
    region: ByteRegionV1


class BundleHostV1(Contract):
    host: str = Field(min_length=1, max_length=253, pattern=r"^[a-z0-9.-]+$")
    count: int = Field(ge=1)
    region: ByteRegionV1


class BundleFactsV1(Contract):
    schema_version: Literal[1] = 1
    file_id: UUID
    path: str = Field(min_length=1, max_length=1024)
    sha256: Hash
    size: int = Field(ge=0)
    line_count: int = Field(ge=0)
    minified: bool
    bundler: Bundler
    bundler_region: ByteRegionV1 | None = None
    source_map: SourceMapV1
    capabilities: tuple[CapabilityHintV1, ...] = Field(default=(), max_length=16)
    hosts: tuple[BundleHostV1, ...] = Field(default=(), max_length=MAX_HOSTS)
    #: True when a cap cut a list, so absence in it proves nothing.
    truncated: bool = False

    def facts_sha256(self) -> str:
        return semantic_digest(self.model_dump(mode="json"))


class BundleSummaryV1(Contract):
    file_id: UUID
    path: str
    bundler: Bundler
    source_map_kind: Literal["none", "external", "inline"]
    minified: bool
    truncated: bool
    facts_sha256: Hash
    sources: int = Field(ge=0)
    hosts: int = Field(ge=0)
    capabilities: int = Field(ge=0)


class BundleListV1(Contract):
    run_id: UUID
    items: tuple[BundleSummaryV1, ...] = Field(max_length=100)
