"""Render a compact Blueprint from a published report and its admitted source."""

import asyncio
import hashlib
from dataclasses import dataclass
from html import escape
from typing import Literal
from uuid import UUID

from pydantic import Field

from app.analyzers.graph.render import TITLE, statement_text
from app.contracts.architecture_report import EvidenceRefV1, RepositoryReportV1
from app.contracts.source_view import DEFAULT_SENSITIVE_PATH_PATTERNS
from app.domain.scope import Contract
from app.ports.source_reader import (
    AdmittedSourceReadV1,
    SourceReaderPort,
    SourceReaderUnavailable,
)
from app.services.analysis_sources import LocatedSource
from app.services.privacy_transform import is_sensitive_path

MAX_FILES = 16
MAX_FILE_BYTES = 256 * 1024
MAX_STATEMENTS_PER_SECTION = 8
MAX_DIAGRAM_EDGES = 12


class BlueprintQuoteRequestV1(Contract):
    evidence: EvidenceRefV1
    exact_quote: str = Field(min_length=1, max_length=4096)


class BlueprintQuoteResultV1(Contract):
    exact_match: bool


class BlueprintClaimRequestV1(Contract):
    claim: str = Field(min_length=1, max_length=4096)


class BlueprintClaimResultV1(Contract):
    status: Literal["supported", "unknown"]
    citations: tuple[str, ...] = ()


@dataclass(frozen=True)
class VerifiedSource:
    digest: str
    data: bytes


def _inline(value: str) -> str:
    clean = " ".join(value.split())
    return (
        escape(clean, quote=False)
        .replace("\\", "\\\\")
        .replace("`", "\\`")
        .replace("[", "\\[")
        .replace("]", "\\]")
    )


class BlueprintEvidenceVerifier:
    """Check snapshot file identity, digest, and coordinates within a bounded read budget."""

    def __init__(
        self, report: RepositoryReportV1, source: LocatedSource, reader: SourceReaderPort | None
    ) -> None:
        self.report, self.source, self.reader = report, source, reader
        self.files = {file.file_id: file for file in source.files}
        self.checked: dict[UUID, VerifiedSource | None] = {}
        self.deadline = asyncio.get_running_loop().time() + 10

    async def cite(self, ref: EvidenceRefV1, *, exact_quote: str | None = None) -> str | None:
        file = self.files.get(ref.file_id)
        if (
            file is None
            or file.path != ref.path
            or not file.eligible
            or file.size_bytes > MAX_FILE_BYTES
            or is_sensitive_path(file.path, DEFAULT_SENSITIVE_PATH_PATTERNS)
            or self.reader is None
        ):
            return None
        if file.file_id not in self.checked:
            if len(self.checked) >= MAX_FILES:
                return None
            self.checked[file.file_id] = None
            try:
                async with asyncio.timeout_at(self.deadline):
                    data = await self.reader.read(
                        AdmittedSourceReadV1(
                            org_id=self.report.org_id,
                            repository_id=self.report.repository_id,
                            snapshot_id=self.report.snapshot_id,
                            file_id=file.file_id,
                            archive=self.source.archive,
                            path=file.path,
                            sha256=file.sha256,
                            size_bytes=file.size_bytes,
                            strip_root=self.source.policy.github_strip_root,
                        )
                    )
            except (SourceReaderUnavailable, TimeoutError):
                return None
            if len(data) == file.size_bytes and hashlib.sha256(data).hexdigest() == file.sha256:
                self.checked[file.file_id] = VerifiedSource(file.sha256, data)
        verified = self.checked[file.file_id]
        if verified is None:
            return None
        location = _inline(file.path)
        if ref.range is not None:
            data, span = verified.data, ref.range
            if span.start_byte >= span.end_byte or span.end_byte > len(data):
                return None
            for offset, line, column in (
                (span.start_byte, span.start_line, span.start_col),
                (span.end_byte, span.end_line, span.end_col),
            ):
                if data.count(b"\n", 0, offset) + 1 != line:
                    return None
                if offset - data.rfind(b"\n", 0, offset) - 1 != column:
                    return None
            if (
                exact_quote is not None
                and data[span.start_byte : span.end_byte] != exact_quote.encode()
            ):
                return None
            location += f":{span.start_line}-{span.end_line}"
        elif ref.fact not in {"file", "manifest"} or exact_quote is not None:
            return None
        return f"{location} (SHA-256 `{verified.digest}`)"


async def render_blueprint(
    report: RepositoryReportV1, source: LocatedSource, reader: SourceReaderPort | None
) -> str:
    verifier = BlueprintEvidenceVerifier(report, source, reader)
    lines = ["# Repository Blueprint", "", f"Snapshot `{report.snapshot_id}`", ""]
    for section in report.sections:
        lines.extend((f"## {TITLE[section.name]}", ""))
        for statement in section.statements[:MAX_STATEMENTS_PER_SECTION]:
            citations = [await verifier.cite(ref) for ref in statement.evidence]
            if statement.kind == "unknown" or not citations or not all(citations):
                lines.append(f"- **Unknown** Evidence could not establish `{statement.code}`.")
            else:
                description = _inline(statement_text(statement))
                verified = ", ".join(citation for citation in citations if citation)
                lines.append(f"- **{statement.kind.title()}** {description} ({verified})")
        lines.append("")

    nodes = {node.id: node for node in report.graph.nodes}
    diagram_ids: dict[str, str] = {}
    edges: list[str] = []
    edge_citations: list[str] = []
    for edge in report.graph.edges[:MAX_DIAGRAM_EDGES]:
        if edge.resolution != "resolved" or edge.target is None:
            continue
        citation = await verifier.cite(edge.evidence)
        if citation is None:
            continue
        for node_id in (edge.source, edge.target):
            diagram_ids.setdefault(node_id, f"N{len(diagram_ids) + 1}")
        src, dst = diagram_ids[edge.source], diagram_ids[edge.target]
        edges.append(f"    {src} --> {dst}")
        edge_citations.append(f"- {src} → {dst} (derived import resolution). {citation}")
    if edges:
        lines.extend(("## Verified dependency excerpts", "", "```mermaid", "flowchart LR"))
        lines.extend(f"    {ident}[{ident}]" for ident in diagram_ids.values())
        lines.extend(edges)
        lines.extend(("```", ""))
        lines.extend(
            f"- {ident} represents {_inline(nodes[key].label)}."
            for key, ident in diagram_ids.items()
        )
        lines.extend(edge_citations)
        lines.append("")
    lines.extend(
        ("## Open questions", "", "- Runtime behavior and design intent require separate evidence.")
    )
    return "\n".join(lines) + "\n"


async def verify_blueprint_claim(
    claim: str, report: RepositoryReportV1, verifier: BlueprintEvidenceVerifier
) -> BlueprintClaimResultV1:
    """Support deterministic report observations only when every cited span still matches."""
    normalized = " ".join(claim.split())
    for section in report.sections:
        for statement in section.statements[:MAX_STATEMENTS_PER_SECTION]:
            if (
                statement.kind != "observation"
                or normalized != " ".join(statement_text(statement).split())
                or statement.evidence_total != len(statement.evidence)
            ):
                continue
            citations = tuple([await verifier.cite(ref) for ref in statement.evidence])
            if citations and all(citations):
                return BlueprintClaimResultV1(
                    status="supported", citations=tuple(ref for ref in citations if ref is not None)
                )
    return BlueprintClaimResultV1(status="unknown")
