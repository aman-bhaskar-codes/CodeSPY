# ruff: noqa: E501
"""The ranked repository map: PageRank properties, the token budget, personalisation and determinism."""

import random
from uuid import uuid4

from app.analyzers.graph.build import FileEntry
from app.contracts.knowledge_graph import KgBudgetV1
from app.core.dsa.pagerank import pagerank
from app.services.knowledge_graph import queries
from app.services.knowledge_graph.facts_source import build_from_facts
from app.services.knowledge_graph.repo_map import build_repo_map, tokens

from tests.ast_facts.test_call_sites import facts_for
from tests.knowledge_graph.test_features import GO

BUDGET = KgBudgetV1()


def test_pagerank_ranks_what_others_lean_on_and_sums_to_one():
    edges = {("a", "hub"): 1.0, ("b", "hub"): 1.0, ("c", "hub"): 1.0, ("hub", "leaf"): 1.0}
    rank = pagerank(["a", "b", "c", "hub", "leaf"], edges)
    assert abs(sum(rank.values()) - 1.0) < 1e-6
    assert max(rank, key=rank.get) in {"hub", "leaf"} and rank["hub"] > rank["a"]


def test_pagerank_handles_cycles_dangling_nodes_and_stray_edges_and_ignores_input_order():
    nodes = ["x", "y", "z", "lonely"]
    edges = {("x", "y"): 1.0, ("y", "x"): 1.0, ("y", "z"): 2.0, ("x", "ghost"): 5.0}
    first = pagerank(nodes, edges)
    shuffled = nodes[:]
    random.Random(3).shuffle(shuffled)  # noqa: S311
    assert first == pagerank(shuffled, dict(reversed(list(edges.items()))))
    assert abs(sum(first.values()) - 1.0) < 1e-6 and set(first) == set(nodes)
    assert pagerank([], {}) == {}


def test_personalisation_pulls_rank_toward_the_focus_and_its_neighbours():
    nodes = ["a", "b", "c", "d"]
    edges = {("a", "b"): 1.0, ("c", "d"): 1.0}
    plain = pagerank(nodes, edges)
    toward = pagerank(nodes, edges, {"a": 1.0})
    assert toward["a"] > plain["a"] and toward["b"] > plain["b"] and toward["c"] < plain["c"]
    assert (
        pagerank(nodes, edges, {"nobody": 1.0}) == plain
    )  # a focus that is not in the graph changes nothing


def graph():
    entries = [
        FileEntry(f.file_id, p, lang, f)
        for p, (lang, src) in GO.items()
        for f in [facts_for(p, lang, src)]
    ]
    return build_from_facts(uuid4(), entries, list(GO))


def test_the_most_relied_on_file_comes_first_with_signatures_and_the_budget_is_respected():
    g = graph()
    built = build_repo_map(g, budget_tokens=2000)
    assert built.files[0].path == "internal/infra/infra.go"  # every feature calls Log
    assert "function Log(m: string)" in built.text
    assert built.tokens <= 2000 and not built.truncated and not built.personalised
    tight = build_repo_map(g, budget_tokens=40)
    assert tight.tokens <= 40 and tight.truncated and 0 < len(tight.files) < tight.total_files
    assert tight.files[0].path == built.files[0].path  # the order is the same, just cut sooner


def test_a_focus_changes_the_ranking_as_expected():
    g = graph()
    plain = build_repo_map(g, budget_tokens=2000)
    focused = build_repo_map(g, budget_tokens=2000, focus_paths=["internal/users"])
    assert focused.personalised
    order = lambda m: [f.path for f in m.files]  # noqa: E731
    assert order(focused).index("internal/users/users.go") < order(plain).index(
        "internal/users/users.go"
    )
    by_symbol = build_repo_map(g, budget_tokens=2000, focus_symbols=["price"])
    assert order(by_symbol).index("internal/orders/orders.go") < order(plain).index(
        "internal/orders/orders.go"
    )
    by_word = build_repo_map(g, budget_tokens=2000, focus_text="how does listOrders work")
    assert order(by_word).index("cmd/shop/main.go") <= order(plain).index("cmd/shop/main.go")


def test_the_map_is_deterministic_and_comes_back_through_the_query():
    g = graph()
    assert build_repo_map(g).text == build_repo_map(g).text
    result = queries.repo_map(g, 1000, [], [], None, BUDGET)
    assert result.operation == "repo_map" and result.rendered and result.summary["files_total"] == 4
    assert (
        result.summary["tokens"] <= 1000
        and result.nodes
        and all(n.kind == "module" for n in result.nodes)
    )


def test_tokens_round_up_and_an_empty_graph_gives_an_empty_map():
    assert tokens("") == 0 and tokens("abcd") == 1 and tokens("abcde") == 2
    from app.services.knowledge_graph.projection import KgGraph

    empty = build_repo_map(KgGraph(uuid4()))
    assert empty.text == "" and empty.files == () and not empty.truncated
