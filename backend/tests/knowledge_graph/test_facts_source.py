# ruff: noqa: E501
"""The knowledge graph built from per-file facts: Go, Java and JavaScript projects, through the same queries."""

from uuid import uuid4

from app.analyzers.graph.build import FileEntry
from app.contracts.knowledge_graph import KgBudgetV1
from app.services.knowledge_graph import queries
from app.services.knowledge_graph.facts_source import build_from_facts
from app.services.knowledge_graph.ids import module_id, symbol_id

from tests.ast_facts.test_call_resolution import GO, JAVA, JS
from tests.ast_facts.test_call_sites import facts_for

BUDGET = KgBudgetV1()


def graph_of(files):
    entries = [
        FileEntry(f.file_id, path, language, f)
        for path, (language, source) in files.items()
        for f in [facts_for(path, language, source)]
    ]
    return build_from_facts(uuid4(), entries, list(files))


def test_a_go_project_becomes_modules_packages_externals_and_resolved_calls():
    graph = graph_of(GO)
    kinds = {n.kind for n in graph.nodes.values()}
    assert {"module", "function", "method", "struct", "external"} <= kinds
    main = symbol_id("cmd.main", "cmd/main.go")
    callees = queries.neighbors(graph, main, ["calls"], "out", 1, BUDGET)
    names = {n.name for n in callees.nodes}
    assert {"Tick", "helper", "Run", "fmt", "builtin"} <= names
    tick = next(e for e in callees.edges if e.target.endswith("util.go") and e.kind == "calls")
    assert tick.resolution == "resolved" and tick.basis == "derived" and tick.evidence.range
    external = [e for e in callees.edges if e.resolution == "external"]
    assert {e.target for e in external} == {"ext:go@fmt", "ext:go@builtin"}
    assert any(e.kind == "imports" and e.target == "pkg:pkg/util" for e in graph.edges)
    assert any(e.kind == "imports" and e.target == "ext:go@fmt" for e in graph.edges)
    assert graph.call_sites_without_target >= 1  # svc.Missing()


def test_impact_follows_calls_across_files():
    graph = graph_of(GO)
    result = queries.impact(graph, symbol_id("pkg.util.Tick", "pkg/util/util.go"), BUDGET)
    assert {n.name for n in result.nodes} == {"Tick", "main"}


def test_java_constructors_and_inheritance_by_name():
    files = {
        **JAVA,
        "demo/Base.java": ("java", "package demo;\n\npublic class Base {}\n"),
        "demo/Child.java": (
            "java",
            "package demo;\n\npublic class Child extends Base implements Runnable {\n    public void run() {}\n}\n",
        ),
    }
    graph = graph_of(files)
    owner = symbol_id("demo.Owner", "demo/Owner.java")
    out = queries.neighbors(graph, owner, ["contains", "calls"], "out", 2, BUDGET)
    assert {"findAll", "helper"} <= {n.name for n in out.nodes}
    constructed = [e for e in graph.out[module_id("demo/Owner.java")] if e.kind == "calls"]
    assert [e.target for e in constructed] == [
        symbol_id("demo.Repo", "demo/Repo.java")
    ]  # a field initialiser
    child = symbol_id("demo.Child", "demo/Child.java")
    inherits = [e for e in graph.out[child] if e.kind == "inherits"]
    assert [e.target for e in inherits] == [symbol_id("demo.Base", "demo/Base.java")]
    assert inherits[0].resolution == "resolved" and inherits[0].basis == "inferred"


def test_javascript_require_becomes_an_import_edge_and_an_ambiguous_call():
    graph = graph_of(JS)
    svc = module_id("lib/svc.js")
    assert {e.target for e in graph.out[svc] if e.kind == "imports"} == {module_id("lib/db.js")}
    go = symbol_id("lib.svc.go", "lib/svc.js")
    run_edges = [e for e in graph.out[go] if e.kind == "calls"]
    assert len(run_edges) == 2 and all(
        e.resolution == "ambiguous" and e.properties["candidates"] == 2 for e in run_edges
    )


def test_search_finds_names_by_rank_and_the_overview_states_resolution_rates():
    graph = graph_of(GO)
    result = queries.search(graph, "run", [], 10, BUDGET)
    assert result.nodes[0].name == "Run"
    paged = queries.search(graph, "pkg/util", [], 10, BUDGET)
    assert any(n.file_path == "pkg/util/util.go" for n in paged.nodes)
    overview = queries.overview(graph, BUDGET)
    assert overview.summary["call_sites"] >= 6 and overview.summary["call_sites_external"] >= 2
    assert "nodes_external" in overview.summary and overview.summary["call_sites_unresolved"] >= 1
