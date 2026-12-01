# ruff: noqa: E501
"""Imports a SCIP index (a precise cross-reference index made by an external indexer) into the knowledge graph (KG-3).

SCIP is a protobuf. This module reads only the fields it needs straight from the wire format, so it adds no
dependency, never runs an indexer and never executes anything from the repository. An index is untrusted
input: sizes, counts and nesting are bounded and every malformed byte raises ``ScipFormatError``.

``merge_scip`` adds ``calls`` and ``references`` edges with basis ``observed`` and ``provider`` ``scip:<tool>``
between declarations the graph already has. A SCIP call replaces the heuristic call edges the graph had for the
same callee name on the same line of the same caller, so the precise answer wins. Nothing is invented: an
occurrence whose caller or target declaration is not in the graph is counted and skipped.
"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Literal

from app.contracts.knowledge_graph import DECLARATION_KINDS, KgEdgeV1, KgEvidenceV1, KgNodeV1
from app.domain.source_ranges import SourceRangeV1
from app.services.knowledge_graph.ids import module_id
from app.services.knowledge_graph.projection import KgGraph

MAX_INDEX_BYTES = 64 * 1024 * 1024
MAX_DOCUMENTS = 100_000
MAX_OCCURRENCES = 5_000_000
MAX_STRING_BYTES = 8192
DEFINITION_ROLE = 1
CALLABLE_KINDS = frozenset({"function", "method"})
TYPE_KINDS = frozenset({"class", "interface", "struct", "enum", "trait"})


class ScipFormatError(ValueError):
    """The bytes are not a well-formed SCIP index, or exceed a bound."""


@dataclass(frozen=True)
class ScipOccurrence:
    symbol: str
    roles: int
    #: Zero-based (start line, start column, end line, end column), as SCIP states them.
    range: tuple[int, int, int, int]


@dataclass(frozen=True)
class ScipDocument:
    path: str
    #: 0 unspecified (UTF-8 in practice), 1 UTF-8, 2 UTF-16, 3 UTF-32 code units.
    encoding: int
    occurrences: tuple[ScipOccurrence, ...]


@dataclass(frozen=True)
class ScipIndex:
    tool: str
    tool_version: str
    documents: tuple[ScipDocument, ...]


@dataclass
class ScipMergeReport:
    tool: str
    added_calls: int = 0
    added_references: int = 0
    replaced_heuristic: int = 0
    skipped_no_source: int = 0
    skipped_no_caller_or_target: int = 0
    skipped_other: int = 0
    paths: set[str] = field(default_factory=set)


# --- protobuf wire reading ------------------------------------------------------------------


def _varint(buf: bytes, pos: int) -> tuple[int, int]:
    value = 0
    shift = 0
    while True:
        if pos >= len(buf) or shift > 63:
            raise ScipFormatError("truncated or oversized varint")
        byte = buf[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, pos
        shift += 7


def _fields(buf: bytes, start: int, end: int) -> Iterator[tuple[int, int, int, int]]:
    """Yield ``(field number, wire type, value or start, end)``; length-delimited values give their byte slice."""
    pos = start
    while pos < end:
        key, pos = _varint(buf, pos)
        number, wire = key >> 3, key & 7
        if number == 0:
            raise ScipFormatError("field number zero")
        if wire == 0:
            value, pos = _varint(buf, pos)
            yield number, wire, value, 0
        elif wire == 2:
            size, pos = _varint(buf, pos)
            if pos + size > end:
                raise ScipFormatError("length runs past its message")
            yield number, wire, pos, pos + size
            pos += size
        elif wire == 1:
            pos += 8
            if pos > end:
                raise ScipFormatError("truncated fixed64")
        elif wire == 5:
            pos += 4
            if pos > end:
                raise ScipFormatError("truncated fixed32")
        else:
            raise ScipFormatError(f"unsupported wire type {wire}")


def _text(buf: bytes, start: int, end: int) -> str:
    if end - start > MAX_STRING_BYTES:
        raise ScipFormatError("string too long")
    try:
        return buf[start:end].decode("utf-8")
    except UnicodeDecodeError:
        raise ScipFormatError("string is not UTF-8") from None


def _packed(buf: bytes, start: int, end: int) -> list[int]:
    out: list[int] = []
    pos = start
    while pos < end:
        value, pos = _varint(buf, pos)
        if value >= 1 << 31:
            raise ScipFormatError("range value out of int32")
        out.append(value)
        if len(out) > 4:
            raise ScipFormatError("range has too many values")
    return out


def _occurrence(buf: bytes, start: int, end: int) -> ScipOccurrence:
    numbers: list[int] = []
    symbol = ""
    roles = 0
    for number, wire, a, b in _fields(buf, start, end):
        if number == 1 and wire == 2:
            numbers.extend(_packed(buf, a, b))
        elif number == 1 and wire == 0:
            numbers.append(a)
        elif number == 2 and wire == 2:
            symbol = _text(buf, a, b)
        elif number == 3 and wire == 0:
            roles = a
    if len(numbers) == 3:  # a single-line range omits its end line
        numbers = [numbers[0], numbers[1], numbers[0], numbers[2]]
    if len(numbers) != 4 or (numbers[2], numbers[3]) < (numbers[0], numbers[1]):
        raise ScipFormatError("occurrence range is malformed")
    return ScipOccurrence(symbol, roles, (numbers[0], numbers[1], numbers[2], numbers[3]))


def _document(buf: bytes, start: int, end: int, budget: list[int]) -> ScipDocument:
    path = ""
    encoding = 0
    occurrences: list[ScipOccurrence] = []
    for number, wire, a, b in _fields(buf, start, end):
        if number == 1 and wire == 2:
            path = _text(buf, a, b)
        elif number == 2 and wire == 2:
            budget[0] += 1
            if budget[0] > MAX_OCCURRENCES:
                raise ScipFormatError("too many occurrences")
            occurrences.append(_occurrence(buf, a, b))
        elif number == 6 and wire == 0:
            encoding = a
    if not path:
        raise ScipFormatError("document without a path")
    return ScipDocument(path, encoding, tuple(occurrences))


def decode_index(data: bytes) -> ScipIndex:
    """Parse the parts of a SCIP ``Index`` the graph needs: the tool, and each document's occurrences."""
    if len(data) > MAX_INDEX_BYTES:
        raise ScipFormatError("index is too large")
    tool = ""
    version = ""
    documents: list[ScipDocument] = []
    budget = [0]
    for number, wire, a, b in _fields(data, 0, len(data)):
        if number == 1 and wire == 2:  # Metadata
            for n2, w2, c, d in _fields(data, a, b):
                if n2 == 2 and w2 == 2:  # ToolInfo
                    for n3, w3, e, f in _fields(data, c, d):
                        if n3 == 1 and w3 == 2:
                            tool = _text(data, e, f)
                        elif n3 == 2 and w3 == 2:
                            version = _text(data, e, f)
        elif number == 2 and wire == 2:
            if len(documents) >= MAX_DOCUMENTS:
                raise ScipFormatError("too many documents")
            documents.append(_document(data, a, b, budget))
    if not tool:
        raise ScipFormatError("index names no tool")
    return ScipIndex(tool[:64], version[:64], tuple(documents))


# --- symbols --------------------------------------------------------------------------------


def symbol_name(symbol: str) -> tuple[str, str] | None:
    """``(name, suffix)`` of a global SCIP symbol's last descriptor, or ``None`` for locals and malformed text.

    A symbol is ``scheme manager package version descriptors``; the last descriptor ends in ``().`` (method or
    function), ``#`` (type), ``.`` (term), ``/`` (namespace) or ``:`` (meta)."""
    if not symbol or symbol.startswith("local "):
        return None
    parts = symbol.split(" ", 4)
    if len(parts) != 5 or not parts[4]:
        return None
    descriptors = parts[4]
    for suffix in ("().", "#", ".", "/", ":"):
        if descriptors.endswith(suffix):
            body = descriptors[: -len(suffix)]
            break
    else:
        return None
    if body.endswith("`"):
        start = body.rfind("`", 0, len(body) - 1)
        name = body[start + 1 : -1] if start >= 0 else ""
    else:
        name = body
        for cut in ("/", "#", "."):
            name = name.rsplit(cut, 1)[-1]
    return (name, suffix) if name else None


# --- merging --------------------------------------------------------------------------------


def _offset(
    source: bytes, line_starts: list[int], line: int, column: int, encoding: int
) -> int | None:
    if not 0 <= line < len(line_starts):
        return None
    begin = line_starts[line]
    end = line_starts[line + 1] if line + 1 < len(line_starts) else len(source)
    text = source[begin:end]
    if encoding in (2, 3):  # columns count UTF-16 or UTF-32 code units
        try:
            decoded = text.decode("utf-8")
        except UnicodeDecodeError:
            return None
        if encoding == 3:
            prefix = decoded[:column]
        else:
            units = 0
            count = 0
            for ch in decoded:
                if units >= column:
                    break
                units += 2 if ord(ch) > 0xFFFF else 1
                count += 1
            prefix = decoded[:count]
        return begin + len(prefix.encode("utf-8"))
    return begin + min(column, len(text))


def _starts(source: bytes) -> list[int]:
    starts = [0]
    for i, byte in enumerate(source):
        if byte == 0x0A:
            starts.append(i + 1)
    return starts


def _rebuild(graph: KgGraph, edges: list[KgEdgeV1]) -> None:
    graph.edges = edges
    graph.out.clear()
    graph.inc.clear()
    for e in edges:
        graph.out[e.source].append(e)
        graph.inc[e.target].append(e)


def extract_precise_edges(
    graph: KgGraph, index: ScipIndex, sources: Mapping[str, bytes]
) -> tuple[list[KgEdgeV1], ScipMergeReport]:
    """The precise call and reference edges an index gives for ``graph``'s declarations (nothing is changed).

    ``sources`` holds the bytes of each analysed file by path; without a file's bytes its occurrences are
    skipped, because an edge's evidence needs byte offsets that SCIP does not carry."""
    report = ScipMergeReport(index.tool)
    provider = f"scip:{index.tool}"
    by_path: dict[str, list[KgNodeV1]] = {}
    for node in graph.nodes.values():
        if (
            node.kind in DECLARATION_KINDS
            and node.kind != "module"
            and node.file_path
            and node.range
        ):
            by_path.setdefault(node.file_path, []).append(node)

    def innermost(path: str, line1: int) -> KgNodeV1 | None:
        best: KgNodeV1 | None = None
        for node in by_path.get(path, ()):
            r = node.range
            if r is not None and r.start_line <= line1 <= r.end_line:
                span = r.end_line - r.start_line
                if (
                    best is None
                    or best.range is None
                    or span < best.range.end_line - best.range.start_line
                ):
                    best = node
        return best

    definitions: dict[str, list[tuple[str, int]]] = {}
    for doc in index.documents:
        for occ in doc.occurrences:
            if occ.roles & DEFINITION_ROLE and symbol_name(occ.symbol) is not None:
                definitions.setdefault(occ.symbol, []).append((doc.path, occ.range[0] + 1))

    module_calls = {
        (e.source, e.evidence.range.start_line, graph.nodes[e.target].name)
        for e in graph.edges
        if e.kind == "calls"
        and e.source.startswith("mod:")
        and e.evidence.range is not None
        and e.target in graph.nodes
    }
    additions: list[KgEdgeV1] = []
    seen: set[tuple[str, str, str, int]] = set()
    for doc in index.documents:
        source = sources.get(doc.path)
        line_starts = _starts(source) if source is not None else []
        for occ in doc.occurrences:
            if occ.roles & DEFINITION_ROLE:
                continue
            named = symbol_name(occ.symbol)
            if named is None or named[1] not in {"().", "#"}:
                continue
            name, suffix = named
            targets = definitions.get(occ.symbol, [])
            if not targets:
                continue  # defined outside the repository
            if source is None:
                report.skipped_no_source += 1
                continue
            line1 = occ.range[0] + 1
            caller = innermost(doc.path, line1)
            caller_id = caller.id if caller is not None else module_id(doc.path)
            if caller is None and (caller_id, line1, name) not in module_calls:
                # Outside any declaration an occurrence may be an import or an export, which SCIP marks no
                # differently from a call. Keep it only where the graph already saw a call on that line.
                report.skipped_other += 1
                continue
            if caller_id not in graph.nodes:
                report.skipped_no_caller_or_target += 1
                continue
            target = None
            for path, def_line in targets[
                :1
            ]:  # a symbol has one definition; extra ones are indexer noise
                target = innermost(path, def_line)
            allowed = CALLABLE_KINDS if suffix == "()." else TYPE_KINDS
            if (
                target is None
                or target.name != name
                or target.kind not in allowed
                or target.id == caller_id
            ):
                report.skipped_no_caller_or_target += 1
                continue
            kind: Literal["calls", "references"] = "calls" if suffix == "()." else "references"
            key = (caller_id, target.id, kind, line1)
            if key in seen:
                continue
            seen.add(key)
            start = _offset(source, line_starts, occ.range[0], occ.range[1], doc.encoding)
            end = _offset(source, line_starts, occ.range[2], occ.range[3], doc.encoding)
            if start is None or end is None or end < start:
                report.skipped_other += 1
                continue
            site = SourceRangeV1(
                start_byte=start,
                end_byte=end,
                start_line=line1,
                end_line=occ.range[2] + 1,
                start_col=start - line_starts[occ.range[0]],
                end_col=end - line_starts[occ.range[2]],
            )
            additions.append(
                KgEdgeV1(
                    source=caller_id,
                    target=target.id,
                    kind=kind,
                    resolution="resolved",
                    basis="observed",
                    evidence=KgEvidenceV1(path=doc.path, range=site),
                    properties={"provider": provider, "line": line1, "callee": name},
                )
            )
            report.paths.add(doc.path)
    report.added_calls = sum(1 for e in additions if e.kind == "calls")
    report.added_references = len(additions) - report.added_calls
    return additions, report


def apply_precise_edges(graph: KgGraph, edges: list[KgEdgeV1]) -> int:
    """Add precise edges to ``graph``; each precise call replaces the heuristic call edges for the same callee name
    on the same line of the same caller. Returns how many heuristic edges were replaced."""
    if not edges:
        return 0
    superseded = {
        (e.source, int(str(e.properties["line"])), str(e.properties["callee"]))
        for e in edges
        if e.kind == "calls" and "line" in e.properties and "callee" in e.properties
    }
    kept: list[KgEdgeV1] = []
    replaced = 0
    for e in graph.edges:
        if (
            e.kind == "calls"
            and e.evidence.range is not None
            and (
                e.source,
                e.evidence.range.start_line,
                graph.nodes[e.target].name if e.target in graph.nodes else "",
            )
            in superseded
            and e.properties.get("provider") is None
        ):
            replaced += 1
            continue
        kept.append(e)
    present = {
        (e.source, e.target, e.kind, e.properties.get("line"))
        for e in kept
        if e.properties.get("provider") is not None
    }
    known = [
        e
        for e in edges
        if e.source in graph.nodes
        and e.target in graph.nodes
        and (e.source, e.target, e.kind, e.properties.get("line")) not in present
    ]
    _rebuild(graph, kept + known)
    return replaced


def merge_scip(graph: KgGraph, index: ScipIndex, sources: Mapping[str, bytes]) -> ScipMergeReport:
    """Extract an index's precise edges and apply them to ``graph``."""
    edges, report = extract_precise_edges(graph, index, sources)
    report.replaced_heuristic = apply_precise_edges(graph, edges)
    return report
