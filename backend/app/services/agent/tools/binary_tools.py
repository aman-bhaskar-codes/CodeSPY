# ruff: noqa: E501
"""Read-only tools over published binary facts (ADR 0017): list, sections, imports, strings,
disassembly and a verifier for the model's own claims. Strings are the redacted ones; the sample's
bytes are never read. Every result cites byte regions as evidence."""

from collections.abc import Sequence
from typing import Annotated

from pydantic import Field

from app.analyzers.binary.verify import (
    BinaryClaimV1,
    BundleClaimV1,
    verify_bundle_claim,
    verify_claim,
)
from app.contracts.agent_events import ByteRangeProvenance, EvidenceRef
from app.contracts.agent_tools import AgentToolArgs, AgentToolResultV1
from app.contracts.binary_facts import BinaryFileFactsV1, ByteRegionV1
from app.contracts.bundle_facts import BundleFactsV1
from app.services.agent.tools.base import Tool, ToolContext, fail, succeed
from app.services.agent.tools.text import evidence_id

OUTPUT_CAP = 8 * 1024
FILE = Annotated[str, Field(min_length=1, max_length=64)]


def _hex(value: int) -> str:
    return f"0x{value:x}"


def _evidence(
    facts: BinaryFileFactsV1, regions: Sequence[ByteRegionV1 | None]
) -> list[EvidenceRef]:
    out: dict[str, EvidenceRef] = {}
    for r in regions:
        if r is None:
            continue
        ident = evidence_id("bin", facts.file_id, r.file_offset, r.length)
        out.setdefault(
            ident,
            EvidenceRef(
                evidence_id=ident,
                provenance=ByteRangeProvenance(
                    artifact_id=str(facts.file_id),
                    start_offset=format(r.file_offset, "x"),
                    end_offset=format(r.file_offset + r.length, "x"),
                ),
            ),
        )
    return list(out.values())[:50]


def _region(r: ByteRegionV1 | None) -> str:
    return f"[{_hex(r.file_offset)}+{r.length}]" if r else ""


def _capped(lines: list[str], hint: str) -> tuple[str, bool]:
    out, size = [], 0
    for i, line in enumerate(lines):
        size += len(line.encode()) + 1
        if size > OUTPUT_CAP:
            out.append(f"... {len(lines) - i} more lines not shown. {hint}")
            return "\n".join(out), True
        out.append(line)
    return "\n".join(out), False


async def _files(ctx: ToolContext) -> list[BinaryFileFactsV1] | AgentToolResultV1:
    if ctx.binary is None:
        return fail("unavailable", "no_binary_facts", "Binary analysis is not available here.")
    files = list(await ctx.binary.files())
    if not files:
        return fail(
            "unavailable",
            "no_binary_facts",
            "No binary analysis is published for this snapshot.",
        )
    return files


async def _one(ctx: ToolContext, file_id: str) -> BinaryFileFactsV1 | AgentToolResultV1:
    files = await _files(ctx)
    if isinstance(files, AgentToolResultV1):
        return files
    for f in files:
        if str(f.file_id) == file_id:
            return f
    return fail("invalid", "unknown_file", "No such binary file. List ids with binary_files.")


class NoArgs(AgentToolArgs):
    pass


class BinaryFiles(Tool):
    name = "binary_files"
    description = (
        "List the native binaries (ELF, PE, Mach-O) analysed in this snapshot with their ids, format, "
        "architecture, completeness and counts. Start here; every other binary tool takes a file_id from this list."
    )
    args_model = NoArgs

    async def run(self, ctx: ToolContext, args: NoArgs) -> AgentToolResultV1:
        files = await _files(ctx)
        if isinstance(files, AgentToolResultV1):
            return files
        lines = [
            f"{f.file_id}  {f.path}  {f.format}/{f.architecture} {f.bits}-bit  status={f.status}  "
            f"sections={len(f.sections)} imports={len(f.imports)} exports={len(f.exports)} "
            f"symbols={len(f.symbols)} strings={len(f.strings)}"
            for f in files
        ]
        body, cut = _capped(lines, "Use the ids above.")
        return succeed(body, summary=f"{len(files)} binaries", partial=cut)


class FileArgs(AgentToolArgs):
    file_id: FILE


class BinarySections(Tool):
    name = "binary_sections"
    description = (
        "Sections of one binary with file offset, length, virtual address, flags and entropy, plus its entry points "
        "and packing indicators. High entropy in a code section hints at packing; it is a hint, not proof."
    )
    args_model = FileArgs

    async def run(self, ctx: ToolContext, args: FileArgs) -> AgentToolResultV1:
        f = await _one(ctx, args.file_id)
        if isinstance(f, AgentToolResultV1):
            return f
        lines = [
            f"section {i} {s.name}  {_region(s.region)}  va={_hex(s.region.virtual_address or 0)}  "
            f"vsize={s.virtual_size}  flags={','.join(s.flags)}  entropy={s.entropy}"
            for i, s in enumerate(f.sections)
        ]
        lines += [f"entry {e.kind}  {_hex(e.address)}" for e in f.entry_points]
        lines += [f"packing {p.kind}: {p.detail}" for p in f.packer_indicators]
        body, cut = _capped(lines or ["no sections were extracted"], "Ask for one file at a time.")
        regions = [s.region for s in f.sections]
        return succeed(
            body,
            summary=f"{len(f.sections)} sections of {f.path}",
            partial=cut or f.status == "partial",
            evidence=_evidence(f, regions),
        )


class SearchArgs(AgentToolArgs):
    file_id: FILE
    query: Annotated[str, Field(max_length=200)] = ""
    limit: Annotated[int, Field(ge=1, le=100)] = 50


class BinaryImports(Tool):
    name = "binary_imports"
    description = (
        "Imported functions of one binary (library and name), optionally filtered by a case-insensitive substring. "
        "An import shows the file refers to a function, not that it is called."
    )
    args_model = SearchArgs

    async def run(self, ctx: ToolContext, args: SearchArgs) -> AgentToolResultV1:
        f = await _one(ctx, args.file_id)
        if isinstance(f, AgentToolResultV1):
            return f
        q = args.query.lower()
        hits = [i for i in f.imports if q in i.name.lower()][: args.limit]
        body, cut = _capped(
            [f"{i.library or '?'}!{i.name}  {_region(i.region)}" for i in hits]
            or ["no import matches"],
            "Narrow the query.",
        )
        return succeed(
            body,
            summary=f"{len(hits)} imports",
            partial=cut or f.status == "partial",
            evidence=_evidence(f, [i.region for i in hits]),
        )


class BinarySymbols(Tool):
    name = "binary_symbols"
    description = (
        "Symbols and exports of one binary (name, kind, address, size), optionally filtered by a case-insensitive "
        "substring. A stripped binary has few or none: that is an unknown, not proof a function is absent."
    )
    args_model = SearchArgs

    async def run(self, ctx: ToolContext, args: SearchArgs) -> AgentToolResultV1:
        f = await _one(ctx, args.file_id)
        if isinstance(f, AgentToolResultV1):
            return f
        q = args.query.lower()
        rows = [
            (s.name, f"{s.kind}  {_hex(s.address)}  size={s.size}", s.region) for s in f.symbols
        ]
        rows += [(e.name, f"export  {_hex(e.address)}", e.region) for e in f.exports]
        hits = [r for r in rows if q in r[0].lower()][: args.limit]
        body, cut = _capped(
            [f"{n}  {d}  {_region(r)}" for n, d, r in hits] or ["no symbol matches"],
            "Narrow the query.",
        )
        return succeed(
            body,
            summary=f"{len(hits)} symbols",
            partial=cut or f.status == "partial",
            evidence=_evidence(f, [r for _, _, r in hits]),
        )


class BinaryStrings(Tool):
    name = "binary_strings"
    description = (
        "Strings found in one binary, REDACTED: secrets are replaced before you see them and long strings are cut. "
        "Each line has the string's sha256 so you can cite it. Filter with a case-insensitive substring."
    )
    args_model = SearchArgs

    async def run(self, ctx: ToolContext, args: SearchArgs) -> AgentToolResultV1:
        f = await _one(ctx, args.file_id)
        if isinstance(f, AgentToolResultV1):
            return f
        q = args.query.lower()
        hits = [s for s in f.strings if q in s.text.lower()][: args.limit]
        body, cut = _capped(
            [
                f"{s.sha256[:16]}  {s.encoding}  {_region(s.region)}  {s.text!r}"
                f"{'  (redacted)' if s.redacted else ''}{'  (truncated)' if s.truncated else ''}"
                for s in hits
            ]
            or ["no string matches"],
            "Narrow the query.",
        )
        return succeed(
            body,
            summary=f"{len(hits)} strings",
            partial=cut or f.status == "partial",
            evidence=_evidence(f, [s.region for s in hits]),
        )


class DisasmArgs(AgentToolArgs):
    file_id: FILE
    label: Annotated[str, Field(max_length=256)] = ""
    limit: Annotated[int, Field(ge=1, le=300)] = 120


class BinaryDisassemble(Tool):
    name = "binary_disassemble"
    description = (
        "Instructions of the disassembled windows of one binary (the entry point and exported functions only; "
        "other code was not disassembled). label filters windows by substring. Static listing, never executed."
    )
    args_model = DisasmArgs

    async def run(self, ctx: ToolContext, args: DisasmArgs) -> AgentToolResultV1:
        f = await _one(ctx, args.file_id)
        if isinstance(f, AgentToolResultV1):
            return f
        windows = [w for w in f.disassembly if args.label.lower() in w.label.lower()]
        lines: list[str] = []
        for w in windows:
            lines.append(f"{w.label}  {w.architecture}  {_region(w.region)}")
            lines += [
                f"  {_hex(i.address)}  {i.mnemonic} {i.operands}".rstrip()
                for i in w.instructions[: args.limit]
            ]
        body, cut = _capped(
            lines
            or [
                "no disassembly window matches; only entry and exported functions are disassembled"
            ],
            "Lower the limit or filter by label.",
        )
        return succeed(
            body,
            summary=f"{len(windows)} windows",
            partial=cut or f.status == "partial",
            evidence=_evidence(f, [w.region for w in windows]),
        )


class VerifyArgs(AgentToolArgs):
    claim: BinaryClaimV1


class BinaryVerify(Tool):
    name = "binary_verify"
    description = (
        "Check one claim you are about to make against the facts. kind is address_in_section (address, section), "
        "symbol_at (name, address), instruction_at (address, mnemonic), imports (name) or string_sha256 (sha256). "
        "The verdict is confirmed, refuted or unknown; state unknown as unknown, never as true."
    )
    args_model = VerifyArgs

    async def run(self, ctx: ToolContext, args: VerifyArgs) -> AgentToolResultV1:
        files = await _files(ctx)
        if isinstance(files, AgentToolResultV1):
            return files
        by_id = {str(f.file_id): f for f in files}
        v = verify_claim(args.claim, by_id)
        f = by_id.get(args.claim.file_id)
        return succeed(
            f"{v.verdict}: {v.reason}",
            summary=v.verdict,
            evidence=_evidence(f, [v.region]) if f else [],
            data={"verdict": v.verdict},
        )


async def _bundles(ctx: ToolContext) -> list[BundleFactsV1] | AgentToolResultV1:
    if ctx.binary is None:
        return fail("unavailable", "no_binary_facts", "Bundle analysis is not available here.")
    found = list(await ctx.binary.bundles())
    if not found:
        return fail("unavailable", "no_bundle_facts", "No JavaScript bundle analysis is published.")
    return found


def _bundle_evidence(b: BundleFactsV1, regions: Sequence[ByteRegionV1 | None]) -> list[EvidenceRef]:
    out: dict[str, EvidenceRef] = {}
    for r in regions:
        if r is None:
            continue
        ident = evidence_id("bundle", b.file_id, r.file_offset, r.length)
        out.setdefault(
            ident,
            EvidenceRef(
                evidence_id=ident,
                provenance=ByteRangeProvenance(
                    artifact_id=str(b.file_id),
                    start_offset=format(r.file_offset, "x"),
                    end_offset=format(r.file_offset + r.length, "x"),
                ),
            ),
        )
    return list(out.values())[:50]


class BundleFiles(Tool):
    name = "bundle_files"
    description = (
        "List the JavaScript bundles (dist/ and build/ scripts) analysed in this snapshot: id, bundler, "
        "minified, source map kind and counts. Every other bundle tool takes a file_id from here."
    )
    args_model = NoArgs

    async def run(self, ctx: ToolContext, args: NoArgs) -> AgentToolResultV1:
        found = await _bundles(ctx)
        if isinstance(found, AgentToolResultV1):
            return found
        lines = [
            f"{b.file_id}  {b.path}  bundler={b.bundler}  minified={b.minified}  "
            f"map={b.source_map.kind}  sources={len(b.source_map.sources)}  hosts={len(b.hosts)}  "
            f"capabilities={len(b.capabilities)}"
            for b in found
        ]
        body, cut = _capped(lines, "Use the ids above.")
        return succeed(body, summary=f"{len(found)} bundles", partial=cut)


class BundleDetails(Tool):
    name = "bundle_details"
    description = (
        "One bundle's bundler signature, source map (with the original source files when the map is inline), "
        "and capability hints (eval, fetch, WebSocket, storage, Electron IPC, Node process, crypto, WebAssembly). "
        "Capability lines are hints from tokens, not proof the code can reach them."
    )
    args_model = FileArgs

    async def run(self, ctx: ToolContext, args: FileArgs) -> AgentToolResultV1:
        found = await _bundles(ctx)
        if isinstance(found, AgentToolResultV1):
            return found
        b = next((x for x in found if str(x.file_id) == args.file_id), None)
        if b is None:
            return fail("invalid", "unknown_file", "No such bundle. List ids with bundle_files.")
        lines = [
            f"{b.path}  bundler={b.bundler}  {_region(b.bundler_region)}  minified={b.minified}",
            f"source map: {b.source_map.kind} {b.source_map.reference or ''} {_region(b.source_map.region)}",
        ]
        lines += [f"source {n}" for n in b.source_map.sources]
        lines += [f"capability {c.name} x{c.count}  {_region(c.region)}" for c in b.capabilities]
        body, cut = _capped(lines, "The source list is long; ask bundle_verify about one file.")
        return succeed(
            body,
            summary=f"details of {b.path}",
            partial=cut or b.truncated,
            evidence=_bundle_evidence(
                b, [b.bundler_region, b.source_map.region, *(c.region for c in b.capabilities)]
            ),
        )


class BundleHosts(Tool):
    name = "bundle_hosts"
    description = (
        "Host names a bundle refers to in its URLs (no paths or queries), optionally filtered by a "
        "case-insensitive substring. A host appearing in a bundle does not mean it is contacted."
    )
    args_model = SearchArgs

    async def run(self, ctx: ToolContext, args: SearchArgs) -> AgentToolResultV1:
        found = await _bundles(ctx)
        if isinstance(found, AgentToolResultV1):
            return found
        b = next((x for x in found if str(x.file_id) == args.file_id), None)
        if b is None:
            return fail("invalid", "unknown_file", "No such bundle. List ids with bundle_files.")
        q = args.query.lower()
        hits = [h for h in b.hosts if q in h.host][: args.limit]
        body, cut = _capped(
            [f"{h.host}  x{h.count}  {_region(h.region)}" for h in hits] or ["no host matches"],
            "Narrow the query.",
        )
        return succeed(
            body,
            summary=f"{len(hits)} hosts",
            partial=cut or b.truncated,
            evidence=_bundle_evidence(b, [h.region for h in hits]),
        )


class BundleVerifyArgs(AgentToolArgs):
    claim: BundleClaimV1


class BundleVerify(Tool):
    name = "bundle_verify"
    description = (
        "Check one claim about a bundle against the facts. kind is host (value: a host name), capability "
        "(value: dynamic_eval, network_fetch, websocket, browser_storage, electron_ipc, node_process, crypto "
        "or webassembly), source (value: an original source path from an inline map) or bundler (value: webpack, "
        "vite, parcel, browserify, esbuild or rollup). The verdict is confirmed, refuted or unknown."
    )
    args_model = BundleVerifyArgs

    async def run(self, ctx: ToolContext, args: BundleVerifyArgs) -> AgentToolResultV1:
        found = await _bundles(ctx)
        if isinstance(found, AgentToolResultV1):
            return found
        by_id = {str(b.file_id): b for b in found}
        v = verify_bundle_claim(args.claim, by_id)
        b = by_id.get(args.claim.file_id)
        return succeed(
            f"{v.verdict}: {v.reason}",
            summary=v.verdict,
            evidence=_bundle_evidence(b, [v.region]) if b else [],
            data={"verdict": v.verdict},
        )


def binary_tools() -> list[Tool]:
    return [
        BinaryFiles(),
        BinarySections(),
        BinaryImports(),
        BinarySymbols(),
        BinaryStrings(),
        BinaryDisassemble(),
        BinaryVerify(),
        BundleFiles(),
        BundleDetails(),
        BundleHosts(),
        BundleVerify(),
    ]
