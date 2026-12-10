"""Static facts about an ELF, PE or Mach-O file with LIEF and Capstone (ADR 0017).

Nothing here executes, loads or emulates the sample. Every region is clamped to the file: a header
that points outside it becomes a diagnostic, never a fact, so the broker's region check can hold.
"""

import hashlib
import math
from collections import Counter
from importlib.metadata import version
from typing import Any
from uuid import UUID

import capstone  # type: ignore[import-untyped]
import lief
from app.analyzers.binary.strings import MAX_STRINGS, extract_strings
from app.contracts.binary_facts import (
    MAX_BINARY_FACTS,
    Architecture,
    BinaryDiagnosticV1,
    BinaryExportV1,
    BinaryFileFactsV1,
    BinaryImportV1,
    BinarySymbolV1,
    ByteRegionV1,
    DisassemblyWindowV1,
    EntryPointV1,
    InstructionV1,
    PackerIndicatorV1,
    SectionFactV1,
)

# Installed distribution versions; capstone 5.0.9 reports a stale ``__version__`` of 5.0.7.
TOOLCHAIN = f"lief-{version('lief')} capstone-{version('capstone')}"
HIGH_ENTROPY = 7.2
PACKER_SECTION_NAMES = frozenset(
    {"upx0", "upx1", "upx2", ".upx0", ".upx1", ".aspack", ".adata", ".themida", ".vmp0", ".vmp1"}
)
DISASSEMBLY_BYTES = 256
DISASSEMBLY_INSTRUCTIONS = 64
MAX_EXPORT_WINDOWS = 8
_ARCH: dict[str, Architecture] = {
    "X86": "x86",
    "X86_64": "x86_64",
    "ARM": "arm",
    "ARM64": "arm64",
    "MIPS": "mips",
    "RISCV": "riscv",
}
_CAPSTONE: dict[str, tuple[int, int]] = {
    "x86": (capstone.CS_ARCH_X86, capstone.CS_MODE_32),
    "x86_64": (capstone.CS_ARCH_X86, capstone.CS_MODE_64),
    "arm": (capstone.CS_ARCH_ARM, capstone.CS_MODE_ARM),
    "arm64": (capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM),
}


class BinaryParseError(ValueError):
    """The bytes are not a binary LIEF can read."""


def entropy(block: bytes) -> float:
    if not block:
        return 0.0
    total = len(block)
    return round(-sum(n / total * math.log2(n / total) for n in Counter(block).values()), 4)


def extract_binary_facts(file_id: UUID, path: str, data: bytes) -> BinaryFileFactsV1:
    parsed = lief.parse(list(data))
    if parsed is None or (isinstance(parsed, lief.MachO.FatBinary) and parsed.size == 0):
        raise BinaryParseError("unparseable")
    diagnostics: list[BinaryDiagnosticV1] = []
    if isinstance(parsed, lief.MachO.FatBinary):
        binary: Any = parsed.at(0)
        diagnostics.append(
            BinaryDiagnosticV1(
                code="unsupported_feature",
                message=f"fat Mach-O: only slice 0 of {parsed.size} described; regions omitted",
            )
        )
        fat = True
    else:
        binary = parsed
        fat = False
    fmt = {lief.Binary.FORMATS.ELF: "elf", lief.Binary.FORMATS.PE: "pe"}.get(binary.format, "macho")
    header = binary.abstract.header
    arch = _ARCH.get(header.architecture.name, "other")
    size = len(data)
    base = binary.imagebase if fmt == "pe" else 0

    sections: list[SectionFactV1] = []
    spans: list[tuple[int, int, int]] = []  # file start, file end, index in ``sections``
    exec_sections: list[tuple[int, int, int, int, int]] = []  # va, va end, offset, end, index
    for item in binary.sections:
        offset, length = int(item.offset), int(item.size)
        if length == 0 and fmt == "elf" and not item.name:
            continue  # the null section
        if fat or offset + length > size:
            if not fat:
                diagnostics.append(
                    BinaryDiagnosticV1(
                        code="malformed_header",
                        message=f"section {item.name!r} runs past the end of the file",
                    )
                )
            continue
        flags: Any = _section_flags(binary, item, fmt)
        virtual = int(getattr(item, "virtual_size", 0) or length)
        index = len(sections)
        va = int(item.virtual_address) + base
        sections.append(
            SectionFactV1(
                name=str(item.name)[:64],
                region=ByteRegionV1(file_offset=offset, length=length, virtual_address=va),
                flags=tuple(flags),
                virtual_size=virtual,
                entropy=entropy(data[offset : offset + min(length, 1 << 20)]),
            )
        )
        spans.append((offset, offset + length, index))
        if "execute" in flags and length:
            exec_sections.append((va, va + length, offset, offset + length, index))

    def section_of(offset: int, length: int) -> int | None:
        for start, end, index in spans:
            if start <= offset and offset + length <= end and end > start:
                return index
        return None

    strings, cut = extract_strings(data, section_of)
    if cut:
        diagnostics.append(
            BinaryDiagnosticV1(code="fact_capacity", message=f"strings capped at {MAX_STRINGS}")
        )

    symbols = _symbols(binary, fmt)
    imports = _imports(binary, fmt)
    exports = _exports(binary, base)
    for label, items in (("symbols", symbols), ("imports", imports), ("exports", exports)):
        if len(items) > MAX_BINARY_FACTS:
            del items[MAX_BINARY_FACTS:]
            diagnostics.append(
                BinaryDiagnosticV1(
                    code="fact_capacity", message=f"{label} capped at {MAX_BINARY_FACTS}"
                )
            )
    if fmt in ("elf", "macho") and not symbols and not fat:
        diagnostics.append(BinaryDiagnosticV1(code="stripped", message="no symbol table"))

    entry_va = int(binary.entrypoint) if not fat else 0
    entry_points: list[EntryPointV1] = []
    windows: list[DisassemblyWindowV1] = []
    indicators = _packer_indicators(sections, imports, fmt, entry_va, exec_sections)
    if any(i.kind != "few_imports" for i in indicators) or len(indicators) > 1:
        diagnostics.append(
            BinaryDiagnosticV1(code="packed", message=f"{len(indicators)} packer indicator(s)")
        )
    if entry_va:
        located = _locate(entry_va, exec_sections, data)
        entry_points.append(
            EntryPointV1(kind="entry", address=entry_va, region=located[0] if located else None)
        )
        if located and arch in _CAPSTONE:
            windows.append(_disassemble("entry", located[0], data, arch, entry_va))
    for export in exports[:MAX_EXPORT_WINDOWS]:
        located = _locate(export.address, exec_sections, data)
        if located and arch in _CAPSTONE:
            windows.append(
                _disassemble(f"export {export.name[:200]}", located[0], data, arch, export.address)
            )
    status: Any = (
        "partial"
        if any(
            d.code
            in ("malformed_header", "truncated_file", "parse_budget_exceeded", "fact_capacity")
            for d in diagnostics
        )
        else "parsed"
    )
    return BinaryFileFactsV1(
        file_id=file_id,
        path=path,
        sha256=hashlib.sha256(data).hexdigest(),
        size=size,
        format=fmt,  # type: ignore[arg-type]
        architecture=arch,
        bits=64 if header.is_64 else 32,
        little_endian=header.endianness == lief.Header.ENDIANNESS.LITTLE,
        toolchain=TOOLCHAIN,
        status=status,
        sections=tuple(sections),
        symbols=tuple(symbols),
        imports=tuple(imports),
        exports=tuple(exports),
        strings=tuple(strings),
        entry_points=tuple(entry_points),
        packer_indicators=tuple(indicators),
        disassembly=tuple(windows),
        diagnostics=tuple(diagnostics),
    )


def _section_flags(binary: Any, item: Any, fmt: str) -> list[str]:
    flags: list[str] = []
    if fmt == "elf":
        names = {f.name for f in item.flags_list}
        if "ALLOC" in names:
            flags.append("read")
        if "WRITE" in names:
            flags.append("write")
        if "EXECINSTR" in names:
            flags += ["execute", "code"]
        if item.type.name == "NOBITS":
            flags.append("bss")
    elif fmt == "pe":
        names = {c.name for c in item.characteristics_lists}
        for source, flag in (
            ("MEM_READ", "read"),
            ("MEM_WRITE", "write"),
            ("MEM_EXECUTE", "execute"),
            ("CNT_CODE", "code"),
            ("CNT_UNINITIALIZED_DATA", "bss"),
        ):
            if source in names:
                flags.append(flag)
        if "CNT_INITIALIZED_DATA" in names:
            flags.append("data")
    else:
        segment = item.segment if item.has_segment else None
        protection = int(segment.init_protection) if segment is not None else 0
        for bit, flag in ((1, "read"), (2, "write"), (4, "execute")):
            if protection & bit:
                flags.append(flag)
        if "execute" in flags:
            flags.append("code")
    return flags


def _symbols(binary: Any, fmt: str) -> list[BinarySymbolV1]:
    out: list[BinarySymbolV1] = []
    for symbol in binary.symbols:
        name = str(symbol.name)
        if not name:
            continue
        kind: Any = "other"
        binding: Any = "other"
        if fmt == "elf":
            kind = {
                "FUNC": "function",
                "OBJECT": "object",
                "SECTION": "section",
                "FILE": "file",
            }.get(symbol.type.name, "other")
            binding = {"LOCAL": "local", "GLOBAL": "global", "WEAK": "weak"}.get(
                symbol.binding.name, "other"
            )
        out.append(
            BinarySymbolV1(
                name=name[:512],
                kind=kind,
                address=max(int(symbol.value), 0),
                size=max(int(getattr(symbol, "size", 0)), 0),
                binding=binding,
            )
        )
    return out


def _imports(binary: Any, fmt: str) -> list[BinaryImportV1]:
    out: list[BinaryImportV1] = []
    if fmt == "pe":
        for library in binary.imports:
            for entry in library.entries:
                if entry.name:
                    out.append(
                        BinaryImportV1(library=str(library.name)[:256], name=str(entry.name)[:512])
                    )
                else:
                    out.append(
                        BinaryImportV1(
                            library=str(library.name)[:256],
                            name=f"#{int(entry.ordinal)}",
                            ordinal=int(entry.ordinal) & 0xFFFF,
                        )
                    )
        return out
    for function in binary.imported_functions:
        if function.name:
            out.append(BinaryImportV1(name=str(function.name)[:512]))
    return out


def _exports(binary: Any, base: int) -> list[BinaryExportV1]:
    out: list[BinaryExportV1] = []
    for function in binary.exported_functions:
        if function.name:
            out.append(BinaryExportV1(name=str(function.name)[:512], address=int(function.address)))
    return out


def _packer_indicators(
    sections: list[SectionFactV1],
    imports: list[BinaryImportV1],
    fmt: str,
    entry_va: int,
    exec_sections: list[tuple[int, int, int, int, int]],
) -> list[PackerIndicatorV1]:
    found: list[PackerIndicatorV1] = []
    for index, section in enumerate(sections):
        if section.name.lower() in PACKER_SECTION_NAMES:
            found.append(
                PackerIndicatorV1(
                    kind="known_packer_section_name",
                    detail=section.name,
                    section=index,
                    region=section.region,
                )
            )
        if (section.entropy or 0) >= HIGH_ENTROPY and section.region.length >= 256:
            found.append(
                PackerIndicatorV1(
                    kind="high_entropy_section",
                    detail=f"entropy {section.entropy}",
                    section=index,
                    region=section.region,
                )
            )
        if "write" in section.flags and "execute" in section.flags:
            found.append(
                PackerIndicatorV1(
                    kind="writable_executable_section",
                    detail=section.name,
                    section=index,
                    region=section.region,
                )
            )
    if fmt == "pe" and len(imports) <= 3 and any("execute" in s.flags for s in sections):
        found.append(PackerIndicatorV1(kind="few_imports", detail=f"{len(imports)} imports"))
    if entry_va and exec_sections and not any(lo <= entry_va < hi for lo, hi, *_ in exec_sections):
        found.append(PackerIndicatorV1(kind="entry_outside_code", detail=hex(entry_va)))
    return found[:64]


def _locate(
    address: int, exec_sections: list[tuple[int, int, int, int, int]], data: bytes
) -> tuple[ByteRegionV1, int] | None:
    for lo, hi, start, end, index in exec_sections:
        if lo <= address < hi:
            offset = start + (address - lo)
            length = min(DISASSEMBLY_BYTES, end - offset)
            if length > 0 and offset + length <= len(data):
                return ByteRegionV1(
                    file_offset=offset, length=length, virtual_address=address, section=index
                ), index
    return None


def _disassemble(
    label: str, region: ByteRegionV1, data: bytes, arch: Architecture, address: int
) -> DisassemblyWindowV1:
    cs_arch, cs_mode = _CAPSTONE[arch]
    decoder = capstone.Cs(cs_arch, cs_mode)
    block = data[region.file_offset : region.file_offset + region.length]
    instructions: list[InstructionV1] = []
    for item in decoder.disasm(block, address):
        if len(instructions) >= DISASSEMBLY_INSTRUCTIONS:
            break
        instructions.append(
            InstructionV1(
                address=item.address,
                size=item.size,
                mnemonic=item.mnemonic[:32],
                operands=item.op_str[:256],
            )
        )
    return DisassemblyWindowV1(
        label=label, region=region, architecture=arch, instructions=tuple(instructions)
    )


__all__ = ["BinaryParseError", "extract_binary_facts"]
