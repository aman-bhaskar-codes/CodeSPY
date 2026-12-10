"""Broker-side checks of container binary facts against the real file (ADR 0017).

The container is not trusted: every byte region must lie inside the file, a region that names a
section must lie inside that section's file bytes, and ids and counts must be coherent. Raises
``BinaryFactsError`` on the first violation.
"""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from app.analyzers.source import AdmittedSourceReader
from app.contracts.binary_facts import BinaryDraftV1, BinaryFileFactsV1, ByteRegionV1
from app.contracts.bundle_facts import BundleFactsV1
from app.contracts.persistence import CoverageV1, ResultBatchV1
from app.contracts.structure import SourceInputV1
from app.domain.errors import DuplicateConflict
from app.domain.scope import RunRef


class BinaryFactsError(ValueError):
    """The facts are not a faithful description of the file."""


def validate_binary_facts(facts: BinaryFileFactsV1, data: bytes) -> None:
    if facts.size != len(data) or facts.sha256 != sha256(data).hexdigest():
        raise BinaryFactsError("facts describe a different file")
    sections = facts.sections
    for index, section in enumerate(sections):
        _inside_file(section.region, len(data), f"section {index}")
        if section.region.section not in (None, index):
            raise BinaryFactsError(f"section {index} names another section")
    _unique_nonempty([s.name for s in sections])
    for label, region in _regions(facts):
        _inside_file(region, len(data), label)
        if region.section is not None:
            if region.section >= len(sections):
                raise BinaryFactsError(f"{label} names a section that does not exist")
            _inside_section(region, sections[region.section].region, label)
    for window in facts.disassembly:
        used = sum(i.size for i in window.instructions)
        if used > window.region.length:
            raise BinaryFactsError(
                f"disassembly window {window.label!r} decodes more bytes than its region"
            )


def validate_bundle_facts(facts: BundleFactsV1, data: bytes) -> None:
    if facts.size != len(data) or facts.sha256 != sha256(data).hexdigest():
        raise BinaryFactsError("facts describe a different file")
    regions = [
        ("bundler", facts.bundler_region),
        ("source map", facts.source_map.region),
        *((f"capability {c.name}", c.region) for c in facts.capabilities),
        *((f"host {h.host}", h.region) for h in facts.hosts),
    ]
    for label, region in regions:
        if region is not None:
            _inside_file(region, len(data), label)
            if data[region.file_offset : region.file_offset + region.length] == b"":
                raise BinaryFactsError(f"{label} names an empty region")
    for host in facts.hosts:
        r = host.region
        if data[r.file_offset : r.file_offset + r.length].decode("ascii", "replace").lower() != (
            host.host
        ):
            raise BinaryFactsError(f"host {host.host} does not match the bytes it cites")


def _unique_nonempty(names: list[str]) -> None:
    seen: set[str] = set()
    for name in names:
        if name and name in seen:
            raise BinaryFactsError(f"duplicate section name {name!r}")
        seen.add(name)


def _inside_file(region: ByteRegionV1, size: int, label: str) -> None:
    if region.file_offset + region.length > size:
        raise BinaryFactsError(f"{label} runs past the end of the file")


def _inside_section(region: ByteRegionV1, section: ByteRegionV1, label: str) -> None:
    start, end = section.file_offset, section.file_offset + section.length
    if region.file_offset < start or region.file_offset + region.length > end:
        raise BinaryFactsError(f"{label} is not inside the section it names")


def _regions(facts: BinaryFileFactsV1) -> list[tuple[str, ByteRegionV1]]:
    found: list[tuple[str, ByteRegionV1]] = []
    for i, symbol in enumerate(facts.symbols):
        if symbol.region:
            found.append((f"symbol {i}", symbol.region))
    for i, item in enumerate(facts.imports):
        if item.region:
            found.append((f"import {i}", item.region))
    for i, export in enumerate(facts.exports):
        if export.region:
            found.append((f"export {i}", export.region))
    for i, text in enumerate(facts.strings):
        found.append((f"string {i}", text.region))
    for i, entry in enumerate(facts.entry_points):
        if entry.region:
            found.append((f"entry point {i}", entry.region))
    for i, indicator in enumerate(facts.packer_indicators):
        if indicator.region:
            found.append((f"packer indicator {i}", indicator.region))
    for i, window in enumerate(facts.disassembly):
        found.append((f"disassembly window {i}", window.region))
    for i, diagnostic in enumerate(facts.diagnostics):
        if diagnostic.region:
            found.append((f"diagnostic {i}", diagnostic.region))
    return found


@dataclass(frozen=True)
class BinaryResult:
    run_ref: RunRef
    draft: BinaryDraftV1
    batch: ResultBatchV1
    digests: dict[str, str]  # file_id -> facts_sha256 (binaries and bundles)


def materialize_binary_facts(
    ref: RunRef, draft: BinaryDraftV1, source: SourceInputV1, root: Path
) -> BinaryResult:
    """Re-read the admitted binaries and accept the container's facts only if they describe them."""
    if (
        draft.request_nonce != source.request_nonce
        or draft.config_hash != source.config_hash
        or draft.toolchain_hash != source.toolchain_hash
        or draft.archive_sha256 != source.archive.sha256
        or draft.policy_hash != source.policy.policy_hash
    ):
        raise DuplicateConflict("binary draft identity differs from the requested source")
    reader = AdmittedSourceReader(source, root)
    admitted = {stored.path: (stored, data) for stored, data in reader.read_binaries()}
    seen: set[str] = set()
    digests: dict[str, str] = {}
    for facts in draft.files:
        entry = admitted.get(facts.path)
        if entry is None or facts.path in seen or facts.file_id != entry[0].file_id:
            raise DuplicateConflict("binary facts cite a file outside the admitted source")
        seen.add(facts.path)
        try:
            validate_binary_facts(facts, entry[1])
        except BinaryFactsError as problem:
            raise DuplicateConflict(f"binary facts rejected: {problem}") from None
        digests[str(facts.file_id)] = facts.facts_sha256()
    bundle_admitted = {stored.path: (stored, data) for stored, data in reader.read_bundles()}
    for bundle in draft.bundles:
        entry = bundle_admitted.get(bundle.path)
        if entry is None or bundle.path in seen or bundle.file_id != entry[0].file_id:
            raise DuplicateConflict("bundle facts cite a file outside the admitted source")
        seen.add(bundle.path)
        try:
            validate_bundle_facts(bundle, entry[1])
        except BinaryFactsError as problem:
            raise DuplicateConflict(f"bundle facts rejected: {problem}") from None
        digests[str(bundle.file_id)] = bundle.facts_sha256()
    coverage = draft.coverage
    if (
        coverage.processed_files != len(draft.files) + len(draft.bundles)
        or coverage.requested_files != reader.requested
        or coverage.inventoried_files != len(source.files)
    ):
        raise DuplicateConflict("binary coverage differs from the admitted source")
    partial = (
        coverage.omitted_files > 0
        or any(f.status == "partial" for f in draft.files)
        or any(b.truncated for b in draft.bundles)
    )
    batch = ResultBatchV1(
        scope=ref,
        disposition="partial" if partial else "completed",
        coverage=CoverageV1(
            status="partial" if partial else "complete",
            scope_description="Static structure of native binaries within the binary_facts adapter",
            admitted_count=coverage.requested_files,
            processed_count=coverage.processed_files,
            omitted_count=coverage.omitted_files,
            truncated=coverage.omitted_files > 0,
        ),
        limitations=[
            "Samples and bundles are analysed statically and never executed.",
            "Strings are redacted and truncated; original bytes are not stored in the facts.",
        ],
    )
    return BinaryResult(run_ref=ref, draft=draft, batch=batch, digests=digests)
