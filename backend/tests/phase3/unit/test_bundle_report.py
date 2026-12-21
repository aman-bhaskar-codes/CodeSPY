"""The bundle section of the report, the bundle tools and the bundle verifier (ADR 0017, R8)."""

import base64
import json
from uuid import UUID

from app.analyzers.binary.report import TEXT, build_binary_report, render_markdown
from app.analyzers.binary.verify import BundleClaimV1, verify_bundle_claim
from app.analyzers.bundle.extract import extract_bundle_facts
from app.services.agent.tools.base import ToolContext
from app.services.agent.tools.binary_tools import binary_tools

A, B = UUID(int=11), UUID(int=12)


def inline() -> bytes:
    body = {"version": 3, "sources": ["src/a.ts"], "sourcesContent": ["x"]}
    return b"\n//# sourceMappingURL=data:application/json;base64," + base64.b64encode(
        json.dumps(body).encode()
    )


JS_A = b"var __webpack_require__={};fetch('https://api.example.com/x');eval(1);" + inline()
JS_B = b"var a=1;"
FACTS = {
    str(A): extract_bundle_facts(A, "dist/a.js", JS_A),
    str(B): extract_bundle_facts(B, "dist/b.js", JS_B),
}


def report():
    return build_binary_report([], list(FACTS.values()))


def test_the_bundle_section_cites_regions_and_names_what_is_unknown():
    r = report()
    sections = {s.name: s for s in r.sections}
    assert r.coverage.bundles == 2 and "bundles" in sections
    for section in r.sections:
        for s in section.statements:
            assert s.code in TEXT, s.code
            if s.kind == "observation":
                assert s.evidence and s.evidence[0].fact == "bundle"
    codes = {s.code for s in sections["unknowns"].statements}
    assert {"unknown.bundler", "unknown.no_source_map", "limitation.bundle_hints"} <= codes
    host_table = sections["bundles"].tables[0]
    assert host_table.rows == (("dist/a.js", "api.example.com", 1),)


def test_the_report_is_deterministic_and_leaks_no_script_text():
    one = report()
    two = build_binary_report([], list(reversed(list(FACTS.values()))))
    assert one.digest() == two.digest() and render_markdown(one) == render_markdown(two)
    assert "eval(1)" not in render_markdown(one)
    assert "JavaScript bundles" in render_markdown(one)


class FakePort:
    async def files(self):
        return []

    async def bundles(self):
        return list(FACTS.values())


async def run(name, **args):
    tool = next(t for t in binary_tools() if t.name == name)
    ctx = ToolContext(sandbox=None, handle=None, binary=FakePort())  # type: ignore[arg-type]
    return await tool.run(ctx, tool.args_model.model_validate_json(json.dumps(args)))


async def test_bundle_tools_list_describe_and_search_hosts():
    listing = await run("bundle_files")
    assert str(A) in listing.content and "bundler=webpack" in listing.content
    details = await run("bundle_details", file_id=str(A))
    assert "source src/a.ts" in details.content and "dynamic_eval" in details.content
    assert {e.provenance.kind for e in details.evidence if e.provenance} == {"byte_range"}
    hosts = await run("bundle_hosts", file_id=str(A), query="example")
    assert "api.example.com" in hosts.content
    bad = await run("bundle_details", file_id="nope")
    assert bad.error_code == "unknown_file"
    verdict = await run(
        "bundle_verify", claim={"kind": "host", "file_id": str(A), "value": "api.example.com"}
    )
    assert verdict.data == {"verdict": "confirmed"}


def claim(kind, value, file=A):
    return BundleClaimV1(kind=kind, file_id=str(file), value=value)


def test_the_bundle_verifier_confirms_refutes_and_admits_unknown():
    v = lambda c: verify_bundle_claim(c, FACTS).verdict  # noqa: E731
    assert v(claim("host", "API.example.com")) == "confirmed"
    assert v(claim("host", "evil.test")) == "refuted"
    assert v(claim("capability", "dynamic_eval")) == "confirmed"
    assert v(claim("capability", "websocket")) == "refuted"
    assert v(claim("source", "src/a.ts")) == "confirmed"
    assert v(claim("source", "src/zzz.ts")) == "refuted"
    assert v(claim("bundler", "webpack")) == "confirmed"
    assert v(claim("bundler", "vite")) == "refuted"
    assert v(claim("bundler", "vite", B)) == "unknown"  # no signature matched
    assert v(claim("source", "src/a.ts", B)) == "unknown"  # no map at all
    assert v(claim("host", "x.test", UUID(int=99))) == "refuted"
