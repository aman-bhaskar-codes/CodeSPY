"""Bundle facts are byte-region evidence, bounded, deterministic, and read without running code."""

import base64
import json
from uuid import UUID

from app.analyzers.bundle.extract import extract_bundle_facts

ID = UUID(int=7)


def facts(js: bytes):
    return extract_bundle_facts(ID, "dist/app.js", js)


def inline_map(sources=("src/a.ts", "src/b.ts"), content=True) -> bytes:
    body = {"version": 3, "sources": list(sources), "mappings": ""}
    if content:
        body["sourcesContent"] = ["x"] * len(sources)
    b64 = base64.b64encode(json.dumps(body).encode())
    return b"\n//# sourceMappingURL=data:application/json;base64," + b64


def test_a_webpack_bundle_with_an_inline_map_lists_its_original_sources():
    js = (
        b"(()=>{var __webpack_require__={};fetch('https://api.example.com/v1');})();" + inline_map()
    )
    f = facts(js)
    assert f.bundler == "webpack"
    assert js[f.bundler_region.file_offset :][: f.bundler_region.length] == b"__webpack_require__"
    assert f.source_map.kind == "inline" and f.source_map.version == 3
    assert f.source_map.sources == ("src/a.ts", "src/b.ts") and f.source_map.has_sources_content
    assert [h.host for h in f.hosts] == ["api.example.com"]
    h = f.hosts[0]
    assert js[h.region.file_offset :][: h.region.length] == b"api.example.com"
    assert {c.name for c in f.capabilities} == {"network_fetch"}


def test_an_external_map_is_named_never_fetched():
    f = facts(b"var a=1;\n//# sourceMappingURL=app.js.map\n")
    assert f.source_map.kind == "external" and f.source_map.reference == "app.js.map"
    assert f.source_map.sources == ()
    assert facts(b"var a=1;").source_map.kind == "none"


def test_a_hostile_inline_map_degrades_to_inline_without_sources():
    js = b"x\n//# sourceMappingURL=data:application/json;base64,!!!notbase64!!!"
    assert facts(js).source_map.kind == "inline"
    arr = base64.b64encode(b"[1,2]")
    assert (
        facts(b"x\n//# sourceMappingURL=data:application/json;base64," + arr).source_map.sources
        == ()
    )


def test_capability_hints_count_and_cite_the_first_hit():
    js = b"eval(a);eval(b);new WebSocket(u);ipcRenderer.send(1);WebAssembly.instantiate(m)"
    caps = {c.name: c for c in facts(js).capabilities}
    assert caps["dynamic_eval"].count == 2 and caps["dynamic_eval"].region.file_offset == 0
    assert set(caps) == {"dynamic_eval", "websocket", "electron_ipc", "webassembly"}


def test_minified_is_judged_by_line_length_and_empty_input_is_fine():
    assert facts(b"a=1;" * 200).minified
    assert not facts(b"a = 1;\n" * 50).minified
    empty = facts(b"")
    assert empty.size == 0 and not empty.minified and empty.bundler == "unknown"


def test_hosts_are_deduplicated_sorted_and_capped():
    js = b"".join(b"https://h%04d.example.org/x;" % i for i in range(300)) + b"http://A.test:8080/p"
    f = facts(js)
    assert len(f.hosts) == 200 and f.truncated
    assert [h.host for h in f.hosts] == sorted(h.host for h in f.hosts)
    again = facts(b"https://b.test/;https://a.test/;https://b.test/")
    assert [(h.host, h.count) for h in again.hosts] == [("a.test", 1), ("b.test", 2)]


def test_the_digest_is_stable_and_no_script_text_is_kept():
    js = b"var secret='AKIAIOSFODNN7EXAMPLE';" + inline_map()
    one, two = facts(js), facts(js)
    assert one.facts_sha256() == two.facts_sha256()
    assert "AKIAIOSFODNN7EXAMPLE" not in one.model_dump_json()
