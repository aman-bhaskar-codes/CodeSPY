# ruff: noqa: E501
"""The SCIP importer, against indexes encoded by hand from the protobuf wire format (no indexer, no download)."""

from pathlib import Path

import pytest
from app.analyzers.scip_import import (
    ScipFormatError,
    decode_index,
    merge_scip,
    symbol_name,
)
from app.services.knowledge_graph.ids import symbol_id

from tests.knowledge_graph.test_facts_source import graph_of

# --- a minimal protobuf encoder, written from the wire-format rules ---------------------------


def varint(n: int) -> bytes:
    out = bytearray()
    while True:
        low = n & 0x7F
        n >>= 7
        out.append(low | (0x80 if n else 0))
        if not n:
            return bytes(out)


def ld(number: int, payload: bytes) -> bytes:
    return varint(number << 3 | 2) + varint(len(payload)) + payload


def vi(number: int, value: int) -> bytes:
    return varint(number << 3) + varint(value)


def occurrence(symbol: str, line: int, col: int, end_col: int, roles: int = 0) -> bytes:
    packed = b"".join(varint(v) for v in (line, col, end_col))
    body = ld(1, packed) + ld(2, symbol.encode())
    return ld(2, body + (vi(3, roles) if roles else b""))


def document(path: str, *occurrences: bytes) -> bytes:
    return ld(2, ld(1, path.encode()) + b"".join(occurrences))


def index(tool: str, *documents: bytes) -> bytes:
    metadata = ld(1, ld(2, ld(1, tool.encode()) + ld(2, b"1.0.0")))
    return metadata + b"".join(documents)


def sym(name: str, suffix: str = "().") -> str:
    return f"scip-typescript npm demo 1.0.0 src/{name}{suffix}"


FILES = {
    "a/one.js": (
        "javascript",
        "function helper() {\n  return 1;\n}\nmodule.exports = { helper };\n",
    ),
    "b/two.js": (
        "javascript",
        "function helper() {\n  return 2;\n}\nmodule.exports = { helper };\n",
    ),
    "main.js": (
        "javascript",
        "const x = require('./a/one');\n\nfunction run() {\n  return helper();\n}\n",
    ),
}
SOURCES = {path: source.encode() for path, (_lang, source) in FILES.items()}
HELPER_ONE = sym("one/helper")
HELPER_TWO = sym("two/helper")


def precise() -> bytes:
    return index(
        "scip-typescript",
        document("a/one.js", occurrence(HELPER_ONE, 0, 9, 15, roles=1)),
        document("b/two.js", occurrence(HELPER_TWO, 0, 9, 15, roles=1)),
        document("main.js", occurrence(HELPER_ONE, 3, 9, 15)),
    )


# --- decoding ---------------------------------------------------------------------------------


def test_a_hand_encoded_index_decodes_to_its_documents_and_ranges():
    parsed = decode_index(precise())
    assert (parsed.tool, parsed.tool_version) == ("scip-typescript", "1.0.0")
    assert [d.path for d in parsed.documents] == ["a/one.js", "b/two.js", "main.js"]
    use = parsed.documents[2].occurrences[0]
    assert use.range == (3, 9, 3, 15) and use.symbol == HELPER_ONE and use.roles == 0


def test_the_wire_format_matches_the_specification_bytes():
    # field 1 (length-delimited) holding "hi" is 0a 02 68 69; field 3 varint 1 is 18 01
    assert ld(1, b"hi") == bytes.fromhex("0a026869") and vi(3, 1) == bytes.fromhex("1801")
    assert varint(300) == bytes.fromhex("ac02")


@pytest.mark.parametrize(
    "data",
    [
        b"\x0a\x05ab",  # length runs past the message
        b"\x80",  # truncated varint
        b"\x00",  # field number zero
        b"\x0b",  # unsupported wire type (start group)
        index("t", ld(2, ld(1, b"p.js") + ld(2, ld(1, varint(1))))),  # a one-value range
        b"",  # names no tool
        ld(1, ld(2, ld(1, b"\xff\xfe"))),  # tool name not UTF-8
        index("t", ld(2, b"")),  # a document without a path
    ],
)
def test_malformed_input_raises_a_format_error_and_nothing_else(data):
    with pytest.raises(ScipFormatError):
        decode_index(data)


def test_symbols_name_their_last_descriptor():
    assert symbol_name(HELPER_ONE) == ("helper", "().")
    assert symbol_name("scip-java maven g 1 com/acme/Order#") == ("Order", "#")
    assert symbol_name("scip-java maven g 1 com/acme/Order#place().") == ("place", "().")
    assert symbol_name("scip-python python demo 1 `my.mod`/run().") == ("run", "().")
    assert symbol_name("local 7") is None and symbol_name("garbage") is None


# --- merging ----------------------------------------------------------------------------------


def test_a_precise_call_replaces_the_ambiguous_heuristic_edge():
    graph = graph_of(FILES)
    run = symbol_id("main.run", "main.js")
    before = [e for e in graph.out[run] if e.kind == "calls"]
    assert before, "the heuristic graph has a call from run"
    report = merge_scip(graph, decode_index(precise()), SOURCES)
    assert report.added_calls == 1 and report.replaced_heuristic == len(before)
    after = [e for e in graph.out[run] if e.kind == "calls"]
    assert len(after) == 1
    edge = after[0]
    assert (
        edge.target == symbol_id("a.one.helper", "a/one.js")
        and edge.resolution == "resolved"
        and edge.basis == "observed"
    )
    assert edge.properties["provider"] == "scip:scip-typescript"
    assert (
        edge.evidence.range
        and edge.evidence.range.start_line == 4
        and edge.evidence.range.start_col == 9
    )
    assert edge in graph.inc[edge.target] and all(
        e not in graph.inc[e.target] for e in before if e.target != edge.target
    )


def test_a_symbol_defined_outside_the_repository_or_in_an_unknown_file_adds_nothing():
    graph = graph_of(FILES)
    count = len(graph.edges)
    outside = index("t", document("main.js", occurrence(sym("lib/other"), 3, 9, 15)))
    assert merge_scip(graph, decode_index(outside), SOURCES).added_calls == 0
    missing_source = merge_scip(graph, decode_index(precise()), {})
    assert missing_source.added_calls == 0 and missing_source.skipped_no_source == 1
    assert len(graph.edges) == count


def test_a_definition_that_does_not_match_a_declaration_is_skipped_not_invented():
    graph = graph_of(FILES)
    wrong = index(
        "t",
        document(
            "a/one.js", occurrence(HELPER_ONE, 1, 9, 15, roles=1)
        ),  # line 2 sits in helper but the name differs
        document("main.js", occurrence(sym("one/renamed"), 3, 9, 15)),
    )
    report = merge_scip(graph, decode_index(wrong), SOURCES)
    assert report.added_calls == 0


def test_a_type_reference_becomes_a_references_edge():
    files = {
        "m.js": ("javascript", "class Box {}\n\nfunction make() {\n  return new Box();\n}\n"),
    }
    graph = graph_of(files)
    box = sym("m/Box", "#")
    data = index(
        "scip-typescript",
        document("m.js", occurrence(box, 0, 6, 9, roles=1), occurrence(box, 3, 13, 16)),
    )
    report = merge_scip(graph, decode_index(data), {"m.js": files["m.js"][1].encode()})
    assert report.added_references == 1
    edge = next(e for e in graph.out[symbol_id("m.make", "m.js")] if e.kind == "references")
    assert edge.target == symbol_id("m.Box", "m.js") and edge.basis == "observed"


def test_columns_in_utf16_units_are_converted_to_byte_offsets():
    prefix = '  return ["😀", '
    text = f"function é() {{}}\nfunction run() {{\n{prefix}é()];\n}}\n"
    graph = graph_of({"u.js": ("javascript", text)})
    target = sym("u/é")
    col = len(prefix.encode("utf-16-le")) // 2  # the emoji is two UTF-16 units but four bytes
    body = (
        ld(1, b"u.js")
        + vi(6, 2)
        + occurrence(target, 0, 9, 10, roles=1)
        + occurrence(target, 2, col, col + 1)
    )
    merge_scip(graph, decode_index(index("t", ld(2, body))), {"u.js": text.encode()})
    edge = next(e for e in graph.out[symbol_id("u.run", "u.js")] if e.properties.get("provider"))
    start = text.encode().index(prefix.encode()) + len(prefix.encode())
    assert edge.evidence.range and edge.evidence.range.start_byte == start
    assert edge.evidence.range.end_byte == start + len("é".encode())


# --- real indexer output: scip-typescript 0.6.2 run once on this fixture (see evals/kg/README.md) ---------

REAL = Path(__file__).resolve().parents[3] / "evals" / "kg" / "fixtures" / "scip-typescript"


def real_graph():
    names = ["a/one.ts", "b/two.ts", "main.ts"]
    sources = {n: (REAL / "src" / n).read_bytes() for n in names}
    files = {n: ("typescript", sources[n].decode()) for n in names}
    return graph_of(files), sources


def test_real_scip_typescript_output_decodes_and_adds_precise_calls():
    graph, sources = real_graph()
    parsed = decode_index((REAL / "index.scip").read_bytes())
    assert parsed.tool == "scip-typescript" and parsed.tool_version == "0.6.2"
    report = merge_scip(graph, parsed, sources)
    assert report.added_calls >= 2
    run = symbol_id("main.run", "main.ts")
    precise = {
        e.target: e
        for e in graph.out[run]
        if e.properties.get("provider") == "scip:scip-typescript"
    }
    helper = symbol_id("a.one.helper", "a/one.ts")
    assert precise[helper].resolution == "resolved" and precise[helper].basis == "observed"
    assert not [
        e
        for e in graph.out[run]
        if e.kind == "calls" and e.target == symbol_id("b.two.helper", "b/two.ts")
    ]
    assert any(e.target.endswith("open@a/one.ts") or "open" in e.target for e in precise.values())
    # the import line is not a call
    assert not [e for e in graph.out["mod:main.ts"] if e.properties.get("provider")]


# --- a case the heuristic gets wrong: same-named methods on two classes, and a renamed re-export ----------

HARD = REAL.parent / "scip-typescript-hard"
TRUTH = {  # (caller, callee) the compiler resolves; labels written from reading the three source files
    ("src.app.pet", "src.models.cat.Cat.save"),
    ("src.app.pet", "src.models.cat.Cat.speak"),
    ("src.app.pet", "src.util.format.format"),
    ("src.app.walk", "src.models.dog.Dog.save"),
    ("src.app.walk", "src.models.dog.Dog.speak"),
    ("src.app.walk", "src.util.format.render"),
    ("src.app.both", "src.app.pet"),
    ("src.app.both", "src.app.walk"),
}


def hard_graph():
    names = sorted(str(p.relative_to(HARD)) for p in (HARD / "src").rglob("*.ts"))
    sources = {n: (HARD / n).read_bytes() for n in names}
    return graph_of({n: ("typescript", sources[n].decode()) for n in names}), sources


def call_pairs(graph):
    pairs = set()
    for e in graph.edges:
        if (
            e.kind == "calls"
            and e.source.startswith("sym:src.app.")
            and e.target.startswith("sym:src.")
            and graph.nodes[e.target].kind
            in {"function", "method"}  # constructor calls are not in the labels
        ):
            pairs.add((e.source.split("@")[0][4:], e.target.split("@")[0][4:], e.resolution))
    return pairs


def score(pairs):
    found = {(a, b) for a, b, _ in pairs}
    return len(found & TRUTH) / len(found), len(found & TRUTH) / len(TRUTH)


def test_scip_is_more_precise_than_the_heuristic_where_names_collide():
    graph, sources = hard_graph()
    heuristic_precision, heuristic_recall = score(call_pairs(graph))
    merge_scip(graph, decode_index((HARD / "index.scip").read_bytes()), sources)
    precision, recall = score(call_pairs(graph))
    assert (
        heuristic_precision < 0.7 and heuristic_recall < 1.0
    )  # ambiguous methods and a missed alias
    assert precision == 1.0 and recall == 1.0
    assert all(resolution == "resolved" for *_, resolution in call_pairs(graph))
