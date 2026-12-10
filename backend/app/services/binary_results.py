"""Broker-side checks of container binary facts against the real file (ADR 0017).

The container is not trusted: every byte region must lie inside the file, a region that names a
section must lie inside that section's file bytes, and ids and counts must be coherent. Raises
``BinaryFactsError`` on the first violation.
"""

from hashlib import sha256

from app.contracts.binary_facts import BinaryFileFactsV1, ByteRegionV1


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
