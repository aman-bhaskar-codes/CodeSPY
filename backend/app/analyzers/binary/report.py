# ruff: noqa: E501
"""Deterministic binary report and Markdown from published binary facts (ADR 0017).

A pure function of the facts: no model, no clock, no randomness. The same facts give the same digest.
"""

import hashlib
import re
from collections import Counter
from collections.abc import Sequence

from app.contracts.architecture_report import Scalar
from app.contracts.binary_facts import BinaryFileFactsV1, ByteRegionV1
from app.contracts.binary_report import (
    MAX_BINARY_REPORT_FILES,
    BinaryEvidenceV1,
    BinaryReportCoverageV1,
    BinaryReportSectionV1,
    BinaryReportV1,
    BinaryStatementV1,
    BinaryTableV1,
)
from app.contracts.bundle_facts import BundleFactsV1

#: Imported names grouped by what they let a program do. Matching is by exact, case-folded name
#: (a trailing ``A``/``W`` of Windows APIs is ignored); a hit is a derivation, never a verdict.
CAPABILITIES: dict[str, frozenset[str]] = {
    "network": frozenset(
        [
            "socket",
            "connect",
            "bind",
            "listen",
            "accept",
            "send",
            "recv",
            "sendto",
            "recvfrom",
            "getaddrinfo",
            "gethostbyname",
            "wsastartup",
            "wsasocket",
            "internetopen",
            "internetconnect",
            "httpsendrequest",
            "urldownloadtofile",
            "winhttpopen",
            "winhttpconnect",
        ]
    ),
    "process": frozenset(
        [
            "execve",
            "execv",
            "execvp",
            "fork",
            "system",
            "popen",
            "posix_spawn",
            "createprocess",
            "createprocessasuser",
            "shellexecute",
            "shellexecuteex",
            "winexec",
            "createremotethread",
        ]
    ),
    "file_system": frozenset(
        [
            "open",
            "fopen",
            "unlink",
            "remove",
            "rename",
            "mkdir",
            "rmdir",
            "createfile",
            "deletefile",
            "movefile",
            "copyfile",
            "findfirstfile",
            "writefile",
            "readfile",
        ]
    ),
    "memory_and_code": frozenset(
        [
            "mmap",
            "mprotect",
            "dlopen",
            "dlsym",
            "loadlibrary",
            "getprocaddress",
            "virtualalloc",
            "virtualprotect",
            "virtualallocex",
            "writeprocessmemory",
            "ptrace",
        ]
    ),
    "crypto": frozenset(
        [
            "cryptacquirecontext",
            "cryptencrypt",
            "cryptdecrypt",
            "cryptcreatehash",
            "bcryptencrypt",
            "bcryptdecrypt",
            "evp_encryptinit_ex",
            "evp_decryptinit_ex",
            "aes_encrypt",
            "sha256_init",
            "md5_init",
        ]
    ),
    "anti_analysis": frozenset(
        [
            "isdebuggerpresent",
            "checkremotedebuggerpresent",
            "ntqueryinformationprocess",
            "outputdebugstring",
            "ptrace",
        ]
    ),
}
_URL = re.compile(r"https?://", re.I)
_IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
_PATH = re.compile(r"(?:^|\s)(?:/[\w.-]+){2,}|[A-Za-z]:\\")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")

TITLE = {
    "overview": "Overview",
    "layout": "Layout",
    "imports_exports": "Imports and exports",
    "strings": "Strings",
    "bundles": "JavaScript bundles",
    "protections": "Protections and packing",
    "unknowns": "What is not known",
    "coverage": "Coverage",
}
TEXT = {
    "overview.file": "{path} is a {bits}-bit {format} file for {architecture} ({size} bytes, {sections} sections).",
    "overview.entry": "{path} has an entry point at address {address}.",
    "overview.summary": "{files} binary files were analyzed: {elf} ELF, {pe} PE, {macho} Mach-O.",
    "layout.section_count": "{path} has {count} sections; {executable} are executable.",
    "layout.high_entropy": "Section {name} of {path} has entropy {entropy}, which is typical of compressed or encrypted data.",
    "imports.count": "{path} imports {imports} names and exports {exports}.",
    "imports.capability": "{path} imports names associated with {capability} ({count}).",
    "strings.count": "{path} contains {count} extracted strings ({redacted} redacted, {truncated} truncated).",
    "strings.categories": "{path} strings include {urls} URLs, {ips} IPv4 addresses, {paths} file paths and {emails} email addresses.",
    "protections.writable_executable": "Section {name} of {path} is both writable and executable.",
    "protections.packer": "{path}: packer indicator {indicator} ({detail}).",
    "protections.stripped": "{path} has no symbol table (stripped).",
    "unknown.hardening_flags": "Hardening flags (NX, PIE, RELRO, stack canary, ASLR, DEP, code signing) are not extracted yet; {path} protections are unknown.",
    "unknown.packed_contents": "{path} shows packer indicators; what its packed contents do is unknown.",
    "unknown.no_symbols": "{path} is stripped; function names and boundaries are unknown beyond imports, exports and the entry point.",
    "unknown.disassembly_is_partial": "Only the entry point and up to {limit} exports are disassembled in {path}; the rest of the code is unknown.",
    "bundles.summary": "{bundles} JavaScript bundles were analyzed: {minified} minified, {mapped} with a source map reference.",
    "bundles.bundler": "{path} looks like a {bundler} bundle.",
    "bundles.source_map": "{path} has a {kind} source map reference ({sources} original sources listed).",
    "bundles.capability": "{path} contains tokens associated with {capability} ({count}).",
    "bundles.hosts": "{path} names {count} host names.",
    "unknown.bundler": "The bundler of {path} is unknown; no known signature matched.",
    "unknown.no_source_map": "{path} has no source map reference; its original source structure is unknown.",
    "unknown.external_map": "{path} points to an external source map that was not fetched; its original sources are unknown.",
    "unknown.bundle_lists_capped": "Lists of {path} were capped; names beyond the cap are unknown.",
    "limitation.bundle_hints": "Bundle capability lines are hints from tokens in minified code, not proof the code can reach them.",
    "coverage.bundles": "Coverage: {bundles} JavaScript bundles analyzed.",
    "coverage.files": "Coverage: {files} files analyzed ({partial} partially).",
    "limitation.static_only": "Samples are analyzed statically and never executed; behavior at run time is not observed.",
    "limitation.strings_redacted": "Strings are redacted and truncated before storage; original bytes are not part of the report.",
    "limitation.capability_hints": "Capability lines are hints from imported names, not proof that the code uses them.",
}
BADGE = {
    "observation": "OBSERVED",
    "derivation": "DERIVED",
    "inference": "INFERRED",
    "unknown": "UNKNOWN",
}


def _ev(f: BinaryFileFactsV1, fact: str, region: ByteRegionV1 | None = None) -> BinaryEvidenceV1:
    return BinaryEvidenceV1(file_id=f.file_id, path=f.path, fact=fact, region=region)  # type: ignore[arg-type]


def _stmt(
    kind: str,
    code: str,
    params: dict[str, object],
    evidence: tuple[BinaryEvidenceV1, ...] = (),
    total: int | None = None,
) -> BinaryStatementV1:
    return BinaryStatementV1(
        kind=kind,  # type: ignore[arg-type]
        code=code,
        params=params,  # type: ignore[arg-type]
        evidence=evidence[:8],
        evidence_total=max(total if total is not None else len(evidence), len(evidence[:8])),
    )


def _folded(name: str) -> str:
    low = name.lower().lstrip("_")
    return low[:-1] if low.endswith(("a", "w")) and low[:-1] in _ALL else low


_ALL = frozenset().union(*CAPABILITIES.values())


def build_binary_report(
    files: list[BinaryFileFactsV1], bundles: Sequence[BundleFactsV1] = ()
) -> BinaryReportV1:
    if len(files) > MAX_BINARY_REPORT_FILES or len(bundles) > MAX_BINARY_REPORT_FILES:
        raise ValueError("too many binary files for one report")
    ordered = sorted(files, key=lambda f: f.path.encode())
    overview: list[BinaryStatementV1] = []
    layout: list[BinaryStatementV1] = []
    imports: list[BinaryStatementV1] = []
    strings: list[BinaryStatementV1] = []
    protections: list[BinaryStatementV1] = []
    unknowns: list[BinaryStatementV1] = []
    layout_rows: list[tuple[Scalar, ...]] = []
    import_rows: list[tuple[Scalar, ...]] = []
    formats = Counter(f.format for f in ordered)
    overview.append(
        _stmt(
            "derivation",
            "overview.summary",
            {
                "files": len(ordered),
                "elf": formats["elf"],
                "pe": formats["pe"],
                "macho": formats["macho"],
            },
        )
    )
    for f in ordered:
        header = (_ev(f, "file"),)
        overview.append(
            _stmt(
                "observation",
                "overview.file",
                {
                    "path": f.path,
                    "bits": f.bits,
                    "format": f.format,
                    "architecture": f.architecture,
                    "size": f.size,
                    "sections": len(f.sections),
                },
                header,
            )
        )
        for entry in f.entry_points:
            overview.append(
                _stmt(
                    "observation",
                    "overview.entry",
                    {"path": f.path, "address": hex(entry.address)},
                    (_ev(f, "entry_point", entry.region),),
                )
            )
        executable = [s for s in f.sections if "execute" in s.flags]
        layout.append(
            _stmt(
                "observation",
                "layout.section_count",
                {"path": f.path, "count": len(f.sections), "executable": len(executable)},
                tuple(_ev(f, "section", s.region) for s in f.sections[:8]) or header,
                len(f.sections),
            )
        )
        for s in f.sections:
            layout_rows.append(
                (
                    f.path,
                    s.name,
                    s.region.file_offset,
                    s.region.length,
                    s.virtual_size,
                    ",".join(s.flags),
                    s.entropy if s.entropy is not None else 0.0,
                )
            )
            if (s.entropy or 0) >= 7.2 and s.region.length >= 256:
                layout.append(
                    _stmt(
                        "derivation",
                        "layout.high_entropy",
                        {"path": f.path, "name": s.name, "entropy": s.entropy or 0.0},
                        (_ev(f, "section", s.region),),
                    )
                )
        imports.append(
            _stmt(
                "observation",
                "imports.count",
                {"path": f.path, "imports": len(f.imports), "exports": len(f.exports)},
                header,
            )
        )
        hits: Counter[str] = Counter()
        for item in f.imports:
            base = _folded(item.name)
            for capability, names in CAPABILITIES.items():
                if base in names:
                    hits[capability] += 1
            import_rows.append((f.path, item.library or "", item.name))
        for capability in sorted(hits):
            imports.append(
                _stmt(
                    "derivation",
                    "imports.capability",
                    {"path": f.path, "capability": capability, "count": hits[capability]},
                    header,
                )
            )
        redacted = sum(1 for s in f.strings if s.redacted)
        truncated = sum(1 for s in f.strings if s.truncated)
        strings.append(
            _stmt(
                "observation",
                "strings.count",
                {
                    "path": f.path,
                    "count": len(f.strings),
                    "redacted": redacted,
                    "truncated": truncated,
                },
                tuple(_ev(f, "string", s.region) for s in f.strings[:8]) or header,
                len(f.strings),
            )
        )
        texts = [s.text for s in f.strings]
        strings.append(
            _stmt(
                "derivation",
                "strings.categories",
                {
                    "path": f.path,
                    "urls": sum(1 for t in texts if _URL.search(t)),
                    "ips": sum(1 for t in texts if _IPV4.search(t)),
                    "paths": sum(1 for t in texts if _PATH.search(t)),
                    "emails": sum(1 for t in texts if _EMAIL.search(t)),
                },
                header,
            )
        )
        for section in f.sections:
            if "write" in section.flags and "execute" in section.flags:
                protections.append(
                    _stmt(
                        "observation",
                        "protections.writable_executable",
                        {"path": f.path, "name": section.name},
                        (_ev(f, "section", section.region),),
                    )
                )
        for indicator in f.packer_indicators:
            protections.append(
                _stmt(
                    "derivation",
                    "protections.packer",
                    {"path": f.path, "indicator": indicator.kind, "detail": indicator.detail},
                    (_ev(f, "packer", indicator.region),),
                )
            )
        stripped = any(d.code == "stripped" for d in f.diagnostics)
        if stripped:
            protections.append(
                _stmt(
                    "observation", "protections.stripped", {"path": f.path}, (_ev(f, "diagnostic"),)
                )
            )
            unknowns.append(_stmt("unknown", "unknown.no_symbols", {"path": f.path}))
        unknowns.append(_stmt("unknown", "unknown.hardening_flags", {"path": f.path}))
        if any(d.code == "packed" for d in f.diagnostics):
            unknowns.append(_stmt("unknown", "unknown.packed_contents", {"path": f.path}))
        unknowns.append(
            _stmt("unknown", "unknown.disassembly_is_partial", {"path": f.path, "limit": 8})
        )
    unknowns += [
        _stmt("unknown", code, {})
        for code in (
            "limitation.static_only",
            "limitation.strings_redacted",
            "limitation.capability_hints",
        )
    ]
    partial = sum(1 for f in ordered if f.status == "partial")
    coverage = [_stmt("derivation", "coverage.files", {"files": len(ordered), "partial": partial})]
    ordered_bundles = sorted(bundles, key=lambda b: b.path.encode())
    bundle_section, bundle_unknowns = _bundle_section(ordered_bundles)
    if ordered_bundles:
        unknowns += bundle_unknowns
        coverage.append(_stmt("derivation", "coverage.bundles", {"bundles": len(ordered_bundles)}))
    sections = (
        BinaryReportSectionV1(name="overview", statements=tuple(overview)),
        BinaryReportSectionV1(
            name="layout",
            statements=tuple(layout),
            tables=(
                BinaryTableV1(
                    name="sections",
                    columns=(
                        "file",
                        "name",
                        "offset",
                        "length",
                        "virtual_size",
                        "flags",
                        "entropy",
                    ),
                    rows=tuple(layout_rows[:200]),
                    rows_total=len(layout_rows),
                ),
            )
            if layout_rows
            else (),
        ),
        BinaryReportSectionV1(
            name="imports_exports",
            statements=tuple(imports),
            tables=(
                BinaryTableV1(
                    name="imports",
                    columns=("file", "library", "name"),
                    rows=tuple(import_rows[:200]),
                    rows_total=len(import_rows),
                ),
            )
            if import_rows
            else (),
        ),
        BinaryReportSectionV1(name="strings", statements=tuple(strings)),
        *((bundle_section,) if ordered_bundles else ()),
        BinaryReportSectionV1(name="protections", statements=tuple(protections)),
        BinaryReportSectionV1(name="unknowns", statements=tuple(unknowns)),
        BinaryReportSectionV1(name="coverage", statements=tuple(coverage)),
    )
    inputs = hashlib.sha256(
        "\n".join(
            [f.facts_sha256() for f in ordered] + [b.facts_sha256() for b in ordered_bundles]
        ).encode()
    ).hexdigest()
    return BinaryReportV1(
        inputs_digest=inputs,
        coverage=BinaryReportCoverageV1(
            files=len(ordered), partial_files=partial, bundles=len(ordered_bundles)
        ),
        sections=sections,
    )


def _bevidence(b: BundleFactsV1, region: ByteRegionV1 | None) -> tuple[BinaryEvidenceV1, ...]:
    return (BinaryEvidenceV1(file_id=b.file_id, path=b.path, fact="bundle", region=region),)


def _bundle_section(
    bundles: list[BundleFactsV1],
) -> tuple[BinaryReportSectionV1, list[BinaryStatementV1]]:
    statements: list[BinaryStatementV1] = [
        _stmt(
            "derivation",
            "bundles.summary",
            {
                "bundles": len(bundles),
                "minified": sum(1 for b in bundles if b.minified),
                "mapped": sum(1 for b in bundles if b.source_map.kind != "none"),
            },
        )
    ]
    unknowns: list[BinaryStatementV1] = []
    host_rows: list[tuple[Scalar, ...]] = []
    for b in bundles:
        if b.bundler == "unknown":
            unknowns.append(_stmt("unknown", "unknown.bundler", {"path": b.path}))
        else:
            statements.append(
                _stmt(
                    "observation",
                    "bundles.bundler",
                    {"path": b.path, "bundler": b.bundler},
                    _bevidence(b, b.bundler_region),
                )
            )
        if b.source_map.kind == "none":
            unknowns.append(_stmt("unknown", "unknown.no_source_map", {"path": b.path}))
        else:
            statements.append(
                _stmt(
                    "observation",
                    "bundles.source_map",
                    {
                        "path": b.path,
                        "kind": b.source_map.kind,
                        "sources": len(b.source_map.sources),
                    },
                    _bevidence(b, b.source_map.region),
                )
            )
            if b.source_map.kind == "external":
                unknowns.append(_stmt("unknown", "unknown.external_map", {"path": b.path}))
        statements += [
            _stmt(
                "observation",
                "bundles.capability",
                {"path": b.path, "capability": c.name.replace("_", " "), "count": c.count},
                _bevidence(b, c.region),
            )
            for c in b.capabilities
        ]
        if b.hosts:
            statements.append(
                _stmt(
                    "observation",
                    "bundles.hosts",
                    {"path": b.path, "count": len(b.hosts)},
                    tuple(
                        BinaryEvidenceV1(
                            file_id=b.file_id, path=b.path, fact="bundle", region=h.region
                        )
                        for h in b.hosts[:8]
                    ),
                    len(b.hosts),
                )
            )
        host_rows += [(b.path, h.host, h.count) for h in b.hosts]
        if b.truncated:
            unknowns.append(_stmt("unknown", "unknown.bundle_lists_capped", {"path": b.path}))
    unknowns.append(_stmt("unknown", "limitation.bundle_hints", {}))
    section = BinaryReportSectionV1(
        name="bundles",
        statements=tuple(statements),
        tables=(
            BinaryTableV1(
                name="hosts",
                columns=("file", "host", "count"),
                rows=tuple(host_rows[:200]),
                rows_total=len(host_rows),
            ),
        )
        if host_rows
        else (),
    )
    return section, unknowns


def render_markdown(report: BinaryReportV1) -> str:
    lines = ["# Binary analysis report", ""]
    if report.coverage.partial_files:
        lines += [
            f"> **Partial:** {report.coverage.partial_files} of {report.coverage.files} files were only partly parsed.",
            "",
        ]
    lines += [
        f"Report digest: `{report.digest()}`  ",
        f"Inputs digest: `{report.inputs_digest}`",
        "",
    ]
    for section in report.sections:
        lines += [f"## {TITLE[section.name]}", ""]
        for s in section.statements:
            template = TEXT.get(s.code)
            text = template.format(**s.params) if template else f"{s.code} {s.params}"
            more = (
                f" (+{s.evidence_total - len(s.evidence)} more evidence)"
                if s.evidence_total > len(s.evidence)
                else ""
            )
            lines.append(f"- **{BADGE[s.kind]}** {text}{more}")
        for table in section.tables:
            lines += ["", f"| {' | '.join(table.columns)} |", f"|{'---|' * len(table.columns)}"]
            lines += [
                f"| {' | '.join(str(c).replace('|', '/') for c in row)} |" for row in table.rows
            ]
            if table.rows_total > len(table.rows):
                lines.append(f"\n_{table.rows_total - len(table.rows)} more rows not shown._")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
