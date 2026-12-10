"""Evidence-first facts about a native binary; every fact cites a byte region (ADR 0017).

``SourceRangeV1`` is UTF-8 and line based, so binaries get their own provenance: a byte region in
the file, optionally with the virtual address and the section it lies in. Nothing here carries
raw sample bytes; strings are redacted and hashed.
"""

from typing import Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from app.contracts.bundle_facts import BundleFactsV1
from app.contracts.byte_region import ByteRegionV1 as ByteRegionV1
from app.contracts.structure import Hash, StructuralCoverageV1
from app.domain.canonical_json import semantic_digest
from app.domain.scope import Contract

BINARY_FACTS_SCHEMA = 1
MAX_BINARY_FACTS = 20000
MAX_DISASSEMBLY_WINDOWS = 64
MAX_STRING_CHARS = 256
BinaryFormat = Literal["elf", "pe", "macho"]
Architecture = Literal["x86", "x86_64", "arm", "arm64", "mips", "riscv", "other"]


class SectionFactV1(Contract):
    name: str = Field(max_length=64)
    region: ByteRegionV1
    flags: tuple[Literal["read", "write", "execute", "code", "data", "bss"], ...] = Field(
        default=(), max_length=6
    )
    #: Size in memory; larger than the file region for zero-filled data.
    virtual_size: int = Field(ge=0, le=2**40)
    entropy: float | None = Field(default=None, ge=0.0, le=8.0)


class BinarySymbolV1(Contract):
    name: str = Field(max_length=512)
    kind: Literal["function", "object", "section", "file", "other"]
    address: int = Field(ge=0, le=2**64 - 1)
    size: int = Field(default=0, ge=0, le=2**40)
    binding: Literal["local", "global", "weak", "other"] = "other"
    region: ByteRegionV1 | None = None


class BinaryImportV1(Contract):
    library: str | None = Field(default=None, max_length=256)
    name: str = Field(max_length=512)
    ordinal: int | None = Field(default=None, ge=0, le=65535)
    region: ByteRegionV1 | None = None


class BinaryExportV1(Contract):
    name: str = Field(max_length=512)
    address: int = Field(ge=0, le=2**64 - 1)
    region: ByteRegionV1 | None = None


class BinaryStringV1(Contract):
    """A string in the file: only redacted, truncated text and the original's hash are kept."""

    encoding: Literal["ascii", "utf8", "utf16le", "utf16be"]
    text: str = Field(max_length=MAX_STRING_CHARS)
    #: SHA-256 of the original, unredacted, untruncated bytes of the string.
    sha256: Hash
    redacted: bool = False
    truncated: bool = False
    region: ByteRegionV1


class EntryPointV1(Contract):
    kind: Literal["entry", "init", "fini", "tls_callback", "main"]
    address: int = Field(ge=0, le=2**64 - 1)
    region: ByteRegionV1 | None = None


class PackerIndicatorV1(Contract):
    kind: Literal[
        "high_entropy_section",
        "known_packer_section_name",
        "few_imports",
        "entry_outside_code",
        "writable_executable_section",
        "overlay_data",
    ]
    detail: str = Field(max_length=256)
    section: int | None = Field(default=None, ge=0, le=65535)
    region: ByteRegionV1 | None = None


class InstructionV1(Contract):
    address: int = Field(ge=0, le=2**64 - 1)
    size: int = Field(ge=1, le=16)
    mnemonic: str = Field(min_length=1, max_length=32)
    operands: str = Field(default="", max_length=256)


class DisassemblyWindowV1(Contract):
    """Instructions decoded from one region, such as the entry point or an exported function."""

    label: str = Field(max_length=256)
    region: ByteRegionV1
    architecture: Architecture
    instructions: tuple[InstructionV1, ...] = Field(max_length=4096)


class BinaryDiagnosticV1(Contract):
    code: Literal[
        "malformed_header",
        "truncated_file",
        "unsupported_feature",
        "fact_capacity",
        "parse_budget_exceeded",
        "stripped",
        "packed",
    ]
    message: str = Field(max_length=256)
    region: ByteRegionV1 | None = None


class BinaryFileFactsV1(Contract):
    schema_version: Literal[1] = 1
    file_id: UUID
    path: str = Field(min_length=1, max_length=1024)
    sha256: Hash
    size: int = Field(ge=0, le=2**40)
    format: BinaryFormat
    architecture: Architecture
    bits: Literal[32, 64]
    little_endian: bool
    toolchain: str = Field(min_length=1, max_length=128)
    status: Literal["parsed", "partial"]
    sections: tuple[SectionFactV1, ...] = Field(default=(), max_length=1024)
    symbols: tuple[BinarySymbolV1, ...] = Field(default=(), max_length=MAX_BINARY_FACTS)
    imports: tuple[BinaryImportV1, ...] = Field(default=(), max_length=MAX_BINARY_FACTS)
    exports: tuple[BinaryExportV1, ...] = Field(default=(), max_length=MAX_BINARY_FACTS)
    strings: tuple[BinaryStringV1, ...] = Field(default=(), max_length=MAX_BINARY_FACTS)
    entry_points: tuple[EntryPointV1, ...] = Field(default=(), max_length=64)
    packer_indicators: tuple[PackerIndicatorV1, ...] = Field(default=(), max_length=64)
    disassembly: tuple[DisassemblyWindowV1, ...] = Field(
        default=(), max_length=MAX_DISASSEMBLY_WINDOWS
    )
    diagnostics: tuple[BinaryDiagnosticV1, ...] = Field(default=(), max_length=64)

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.status == "parsed" and any(d.code in _PARTIAL_CODES for d in self.diagnostics):
            raise ValueError("a file with parse problems cannot be marked parsed")
        return self

    def facts_sha256(self) -> str:
        return semantic_digest(self.model_dump(mode="json"))


_PARTIAL_CODES = frozenset(
    {"malformed_header", "truncated_file", "parse_budget_exceeded", "fact_capacity"}
)


class BinaryDraftV1(Contract):
    """Container output, validated again by the broker against the original archive."""

    schema_version: Literal[1] = 1
    request_nonce: str = Field(min_length=1, max_length=128)
    config_hash: Hash
    toolchain_hash: Hash
    archive_sha256: Hash
    policy_hash: Hash
    files: tuple[BinaryFileFactsV1, ...] = Field(default=(), max_length=100)
    #: JavaScript bundles analysed by the same adapter (``dist/`` and ``build/`` scripts).
    bundles: tuple[BundleFactsV1, ...] = Field(default=(), max_length=100)
    coverage: StructuralCoverageV1

    @model_validator(mode="after")
    def unique_files(self) -> Self:
        ids = [f.file_id for f in self.files] + [b.file_id for b in self.bundles]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate file facts")
        return self


BinaryPart = Literal[
    "sections",
    "symbols",
    "imports",
    "exports",
    "strings",
    "entry_points",
    "packer_indicators",
    "disassembly",
    "diagnostics",
]
BINARY_PARTS: tuple[str, ...] = (
    "sections",
    "symbols",
    "imports",
    "exports",
    "strings",
    "entry_points",
    "packer_indicators",
    "disassembly",
    "diagnostics",
)


class BinaryFileSummaryV1(Contract):
    file_id: UUID
    path: str
    format: BinaryFormat
    architecture: Architecture
    status: Literal["parsed", "partial"]
    facts_sha256: Hash
    sections: int = Field(ge=0)
    symbols: int = Field(ge=0)
    imports: int = Field(ge=0)
    exports: int = Field(ge=0)
    strings: int = Field(ge=0)


class BinarySnapshotSummaryV1(Contract):
    run_id: UUID
    snapshot_id: UUID
    files: int = Field(ge=0)
    formats: dict[str, int]
    sections: int = Field(ge=0)
    symbols: int = Field(ge=0)
    imports: int = Field(ge=0)
    exports: int = Field(ge=0)
    strings: int = Field(ge=0)


class BinaryFilePageV1(Contract):
    run_id: UUID
    items: tuple[BinaryFileSummaryV1, ...] = Field(max_length=200)
    next_after: str | None = None


class BinaryFileOverviewV1(Contract):
    """A file's facts without the long lists; those are read by part."""

    run_id: UUID
    summary: BinaryFileSummaryV1
    size: int = Field(ge=0)
    bits: Literal[32, 64]
    little_endian: bool
    toolchain: str
    counts: dict[str, int]


class BinaryPartPageV1(Contract):
    run_id: UUID
    file_id: UUID
    part: BinaryPart
    total: int = Field(ge=0)
    #: Items exactly as stored in the facts for that part, in stored order.
    items: tuple[dict[str, object], ...] = Field(max_length=500)
    next_offset: int | None = None


MAX_BYTES_WINDOW = 4096


class BinaryBytesSegmentV1(Contract):
    """A run of bytes in a window: shown as hex, or masked because it is not structural."""

    offset: int = Field(ge=0, le=2**40)
    length: int = Field(ge=1, le=MAX_BYTES_WINDOW)
    #: ``header`` (before the first section), ``code`` (an executable section) or ``masked``.
    kind: Literal["header", "code", "masked"]
    section: str | None = Field(default=None, max_length=64)
    #: Lowercase hex of the bytes; absent exactly when the segment is masked.
    hex: str | None = Field(default=None, max_length=MAX_BYTES_WINDOW * 2)

    @model_validator(mode="after")
    def _hex_matches(self) -> Self:
        if (self.kind == "masked") != (self.hex is None):
            raise ValueError("hex is present exactly for unmasked segments")
        if self.hex is not None and len(self.hex) != self.length * 2:
            raise ValueError("hex length must be twice the segment length")
        return self


class BinaryBytesWindowV1(Contract):
    """A window of a binary's bytes under the structure-only rule (ADR 0017).

    Only headers (the bytes before the first section) and executable sections are shown; all other
    bytes are masked so that secrets in data sections never leave the server.
    """

    file_id: UUID
    path: str = Field(max_length=1024)
    sha256: Hash
    total_size: int = Field(ge=0, le=2**40)
    offset: int = Field(ge=0, le=2**40)
    length: int = Field(ge=0, le=MAX_BYTES_WINDOW)
    segments: tuple[BinaryBytesSegmentV1, ...] = Field(max_length=MAX_BYTES_WINDOW)
    #: Where the next window starts, absent at the end of the file.
    next_offset: int | None = None
