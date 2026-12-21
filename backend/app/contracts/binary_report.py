"""Evidence-first report about native binaries (ADR 0017).

Same discipline as the architecture report: every statement is an observation (read from a fact),
a derivation (computed from observations), an inference or an unknown, and is a template code plus
scalar parameters, so text never carries sample bytes. Evidence points at byte regions of the file.
What the facts cannot settle is an explicit unknown, never silence.
"""

from typing import Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from app.contracts.architecture_report import Scalar, StatementKind
from app.contracts.binary_facts import ByteRegionV1
from app.domain.canonical_json import semantic_digest
from app.domain.scope import Contract

BinaryFactKind = Literal[
    "file",
    "section",
    "symbol",
    "import",
    "export",
    "string",
    "entry_point",
    "packer",
    "diagnostic",
    "bundle",
]
BinarySectionName = Literal[
    "overview",
    "layout",
    "imports_exports",
    "strings",
    "bundles",
    "protections",
    "unknowns",
    "coverage",
]
MAX_BINARY_REPORT_FILES = 100


class BinaryEvidenceV1(Contract):
    file_id: UUID
    path: str = Field(min_length=1, max_length=1024)
    fact: BinaryFactKind
    region: ByteRegionV1 | None = None


class BinaryStatementV1(Contract):
    kind: StatementKind
    code: str = Field(min_length=1, max_length=96, pattern=r"^[a-z][a-z0-9_.]*$")
    params: dict[str, Scalar] = Field(default_factory=dict, max_length=16)
    evidence: tuple[BinaryEvidenceV1, ...] = Field(default=(), max_length=8)
    evidence_total: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if any(isinstance(v, str) and len(v) > 512 for v in self.params.values()):
            raise ValueError("parameter values are bounded")
        if self.evidence_total < len(self.evidence):
            raise ValueError("evidence_total cannot be below the evidence shown")
        if self.kind == "observation" and not self.evidence:
            raise ValueError("an observation needs evidence")
        return self


class BinaryTableV1(Contract):
    name: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    columns: tuple[str, ...] = Field(min_length=1, max_length=12)
    rows: tuple[tuple[Scalar, ...], ...] = Field(default=(), max_length=200)
    rows_total: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def rectangular(self) -> Self:
        if any(len(row) != len(self.columns) for row in self.rows):
            raise ValueError("table rows must match the columns")
        if self.rows_total < len(self.rows):
            raise ValueError("rows_total cannot be below the rows shown")
        return self


class BinaryReportSectionV1(Contract):
    name: BinarySectionName
    statements: tuple[BinaryStatementV1, ...] = Field(default=(), max_length=300)
    tables: tuple[BinaryTableV1, ...] = Field(default=(), max_length=8)


class BinaryReportCoverageV1(Contract):
    files: int = Field(ge=0)
    partial_files: int = Field(ge=0)
    bundles: int = Field(default=0, ge=0)


class BinaryReportV1(Contract):
    schema_version: Literal[1] = 1
    inputs_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    coverage: BinaryReportCoverageV1
    sections: tuple[BinaryReportSectionV1, ...] = Field(max_length=16)

    @model_validator(mode="after")
    def unique_sections(self) -> Self:
        if len({s.name for s in self.sections}) != len(self.sections):
            raise ValueError("duplicate section")
        return self

    def digest(self) -> str:
        return semantic_digest(self.model_dump(mode="json"))


class BinaryReportMarkdownV1(Contract):
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    markdown: str = Field(max_length=2_000_000)
