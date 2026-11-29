# ruff: noqa: E501
"""The graph read model and its operations on a small synthetic graph, with budgets (no database)."""

import pytest
from app.contracts.knowledge_graph import KgBudgetV1
from app.services.knowledge_graph import queries
from app.services.knowledge_graph.ids import GraphIdError, decode, encode, module_id, symbol_id

from tests.knowledge_graph.support import sample

BUDGET = KgBudgetV1()


@pytest.mark.parametrize(
    "parts",
    [
        ("pkg.a.f", "pkg/a.py"),
        ("名前.関数", "ソース/ファイル.py"),
        ("a@b:c d%e", "dir with space/x@y.py"),
        ("Q" * 1500, "p/" + "d/" * 200 + "f.py"),
    ],
)
def test_ids_round_trip_including_unicode_and_long_names(parts):
    ident = encode("sym", *parts)
    assert decode(ident) == ("sym", parts)


def test_bad_ids_are_refused():
    for bad in ["", "nope", "xyz:abc", "sym:", "sym" + ":" * 3 + "x" * 5000]:
        with pytest.raises(GraphIdError):
            decode(bad)
    with pytest.raises(GraphIdError):
        encode("sym")


def test_the_read_model_hides_sites_and_folds_them_into_edges():
    graph, _ = sample()
    kinds = {n.kind for n in graph.nodes.values()}
    assert kinds == {"module", "class", "function", "method"}  # no call or import nodes
    assert (
        graph.call_sites == 4
        and graph.call_sites_without_target == 1
        and graph.call_sites_ambiguous == 1
    )
    calls = [e for e in graph.edges if e.kind == "calls"]
    by_target = {e.target: e for e in calls}
    resolved = by_target[symbol_id("pkg.b.g", "pkg/b.py")]
    assert resolved.resolution == "resolved" and resolved.basis == "derived"
    assert resolved.source == symbol_id("pkg.a.f", "pkg/a.py") and resolved.properties["line"] == 10
    ambiguous = [e for e in calls if e.resolution == "ambiguous"]
    assert len(ambiguous) == 2 and all(
        e.basis == "inferred" and e.properties["candidates"] == 2 for e in ambiguous
    )
    imports = [e for e in graph.edges if e.kind == "imports"]
    assert [(e.source, e.target) for e in imports] == [
        (module_id("pkg/a.py"), module_id("pkg/b.py"))
    ]
    assert all(e.evidence.path and e.evidence.range and e.evidence.evidence_id for e in graph.edges)
    assert all(n.evidence.path and n.evidence.range for n in graph.nodes.values())


def test_a_redefinition_keeps_both_nodes_told_apart_by_line():
    graph, _ = sample()
    ids = [i for i in graph.nodes if "pkg.b.h" in i]
    assert len(ids) == 2 and any(i.endswith("#8") for i in ids)


def test_symbol_shows_the_node_and_its_edges():
    graph, _ = sample()
    f = symbol_id("pkg.a.f", "pkg/a.py")
    result = queries.symbol(graph, f, BUDGET)
    assert result.nodes[0].id == f
    assert {e.kind for e in result.edges} == {"contains", "calls"}
    assert not result.truncated


def test_neighbors_respects_direction_kinds_and_depth():
    graph, _ = sample()
    f = symbol_id("pkg.a.f", "pkg/a.py")
    out = queries.neighbors(graph, f, ["calls"], "out", 1, BUDGET)
    assert {n.name for n in out.nodes} == {"f", "g", "h"} and all(
        e.kind == "calls" for e in out.edges
    )
    callers = queries.neighbors(graph, f, ["calls"], "in", 1, BUDGET)
    assert {n.name for n in callers.nodes} == {"f", "test_f"}
    deep = queries.neighbors(
        graph, symbol_id("tests.test_a.test_f", "tests/test_a.py"), ["calls"], "out", 2, BUDGET
    )
    assert {"test_f", "f", "g", "h"} <= {n.name for n in deep.nodes}


def test_neighbors_stops_at_its_budget_and_says_so():
    graph, _ = sample()
    small = KgBudgetV1(max_nodes=2, max_edges=400)
    result = queries.neighbors(graph, symbol_id("pkg.a.f", "pkg/a.py"), [], "both", 3, small)
    assert result.truncated and result.truncation_reason == "nodes" and len(result.nodes) <= 2
    few = queries.neighbors(
        graph, symbol_id("pkg.a.f", "pkg/a.py"), [], "both", 3, KgBudgetV1(max_edges=1)
    )
    assert few.truncated and few.truncation_reason == "edges" and len(few.edges) <= 1
    visited = queries.neighbors(
        graph, symbol_id("pkg.a.f", "pkg/a.py"), [], "both", 3, KgBudgetV1(max_visited=1)
    )
    assert visited.truncated and visited.truncation_reason == "visited"


def test_the_wall_clock_budget_stops_a_slow_query():
    graph, _ = sample()
    ticks = iter(range(0, 10_000, 5))  # each reading is five seconds later
    result = queries.neighbors(
        graph,
        symbol_id("pkg.a.f", "pkg/a.py"),
        [],
        "both",
        3,
        BUDGET,
        clock=lambda: float(next(ticks)),
    )
    assert result.truncated and result.truncation_reason == "time"


def test_path_finds_the_shortest_directed_paths():
    graph, _ = sample()
    start = symbol_id("tests.test_a.test_f", "tests/test_a.py")
    end = symbol_id("pkg.b.g", "pkg/b.py")
    result = queries.path(graph, start, end, ["calls"], BUDGET)
    assert result.summary["paths"] == 1 and result.summary["length"] == 2
    assert [e.kind for e in result.edges] == ["calls", "calls"]
    nothing = queries.path(graph, end, start, ["calls"], BUDGET)
    assert nothing.summary["paths"] == 0 and not nothing.truncated


def test_impact_is_the_reverse_closure_grouped_by_file_with_covering_tests():
    graph, _ = sample()
    result = queries.impact(graph, symbol_id("pkg.b.g", "pkg/b.py"), BUDGET)
    assert {n.name for n in result.nodes} == {"g", "f", "test_f"}
    assert result.summary == {"affected": 2, "files": 2, "tests": 1}
    assert {g.key for g in result.groups} == {"pkg/a.py", "tests/test_a.py"}


def test_overview_counts_kinds_languages_hubs_and_the_unresolved_rate():
    graph, _ = sample()
    result = queries.overview(graph, BUDGET)
    assert result.summary["nodes_function"] == 5 and result.summary["call_sites"] == 4
    assert (
        result.summary["call_sites_unresolved"] == 1
        and result.summary["call_unresolved_rate"] == 0.25
    )
    assert {"language:python", "package:pkg", "package:tests"} <= {g.key for g in result.groups}
    assert result.nodes[0].name in {"f", "pkg.b", "pkg.a", "h"}  # a hub


def test_file_outline_lists_the_symbols_of_a_file_with_call_counts():
    graph, _ = sample()
    result = queries.file_outline(graph, "pkg/a.py", BUDGET)
    assert [n.name for n in result.nodes] == ["a", "C", "m", "f"]
    f = next(n for n in result.nodes if n.name == "f")
    assert f.properties["calls_out"] == 3 and f.properties["calls_in"] == 1


def test_an_unknown_node_is_an_error_not_an_empty_answer():
    graph, _ = sample()
    with pytest.raises(queries.UnknownNodeError):
        queries.symbol(graph, "sym:nope@nowhere.py", BUDGET)


def test_a_dense_graph_stops_at_the_budget_with_truncated_true():
    from tests.knowledge_graph.support import Builder

    b = Builder()
    hub = b.node("hub", "function", "x/hub.py", "x.hub")
    module = b.node("mod", "module", "x/hub.py", "x.hub")
    b.child(module, hub)
    for i in range(3000):
        leaf = b.node(f"leaf{i}", "function", f"x/l{i}.py", f"x.l{i}")
        site = b.node(f"site{i}", "call", "x/hub.py", "hub")
        b.child(hub, site)
        b.calls(site, leaf)
    graph = b.graph()
    hub_id = symbol_id("x.hub", "x/hub.py")
    result = queries.neighbors(
        graph, hub_id, ["calls"], "out", 1, KgBudgetV1(max_nodes=100, max_edges=200)
    )
    assert result.truncated and result.truncation_reason == "nodes"
    assert len(result.nodes) == 100 and result.budget_used.nodes == 100
    impact = queries.impact(graph, symbol_id("x.l5", "x/l5.py"), KgBudgetV1(max_nodes=10))
    assert impact.truncated is False and {n.name for n in impact.nodes} == {"l5", "hub"}
