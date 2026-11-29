# ruff: noqa: E501
"""Entrypoints and features in the knowledge graph: derivation rules, the graph nodes they become, the queries."""

from uuid import uuid4

from app.analyzers.graph.build import FileEntry
from app.analyzers.graph.features import PLATFORM, derive_features, slugify
from app.contracts.knowledge_graph import KgBudgetV1
from app.services.knowledge_graph import queries
from app.services.knowledge_graph.facts_source import build_from_facts
from app.services.knowledge_graph.ids import symbol_id

from tests.ast_facts.test_call_sites import facts_for

BUDGET = KgBudgetV1()


def test_features_claim_what_their_seeds_reach_and_share_nothing_twice():
    edges = {"a": ["x"], "x": ["y"], "b": ["y", "z"], "y": [], "z": []}
    features = {
        f.slug: f
        for f in derive_features({"orders": ["a"], "users": ["b"]}, lambda n: edges.get(n, []))
    }
    assert set(features["orders"].members) == {"a", "x"}
    assert features["users"].members["b"] == 0 and "z" in features["users"].members
    # y is reached by both at 2 and 1 hops: the nearer feature (users, 1 hop) owns it, once
    owners = [f.slug for f in features.values() if "y" in f.members]
    assert owners == ["users"]


def test_a_declaration_reached_from_most_features_is_platform_not_claimed_by_all():
    graph = {"h1": ["log"], "h2": ["log"], "h3": ["log", "own3"], "log": [], "own3": []}
    features = {
        f.slug: f
        for f in derive_features(
            {"a": ["h1"], "b": ["h2"], "c": ["h3"]}, lambda n: graph.get(n, [])
        )
    }
    assert (
        PLATFORM in features
        and set(features[PLATFORM].members) == {"log"}
        and features[PLATFORM].platform
    )
    assert "log" not in features["a"].members and "own3" in features["c"].members
    # two groups are too few to call anything shared
    pair = {f.slug for f in derive_features({"a": ["h1"], "b": ["h2"]}, lambda n: graph.get(n, []))}
    assert PLATFORM not in pair


def test_depth_is_bounded_and_naming_is_deterministic():
    chain = {str(i): [str(i + 1)] for i in range(20)}
    feature = derive_features({"x": ["0"]}, lambda n: chain.get(n, []), depth=6)[0]
    assert max(feature.members.values()) == 6 and len(feature.members) == 7
    assert slugify("Orders API") == "orders-api" and slugify("!!!") == "root"


GO = {
    "cmd/shop/main.go": (
        "go",
        'package main\n\nimport (\n\t"github.com/gin-gonic/gin"\n\t"example.com/shop/internal/orders"\n\t"example.com/shop/internal/users"\n\t"example.com/shop/internal/infra"\n)\n\nfunc main() {\n\tr := gin.Default()\n\tr.GET("/orders", listOrders)\n\tr.GET("/users", listUsers)\n\tr.GET("/health", health)\n}\n\nfunc listOrders(c *gin.Context) { orders.List() }\n\nfunc listUsers(c *gin.Context) { users.List() }\n\nfunc health(c *gin.Context) { infra.Log("ok") }\n',
    ),
    "internal/orders/orders.go": (
        "go",
        'package orders\n\nimport "example.com/shop/internal/infra"\n\nfunc List() {\n\tprice()\n\tinfra.Log("orders")\n}\n\nfunc price() {}\n',
    ),
    "internal/users/users.go": (
        "go",
        'package users\n\nimport "example.com/shop/internal/infra"\n\nfunc List() {\n\tinfra.Log("users")\n}\n',
    ),
    "internal/infra/infra.go": ("go", "package infra\n\nfunc Log(m string) {}\n"),
}


def graph_of(files):
    entries = [
        FileEntry(f.file_id, p, lang, f)
        for p, (lang, src) in files.items()
        for f in [facts_for(p, lang, src)]
    ]
    return build_from_facts(uuid4(), entries, list(files))


def test_entrypoints_become_nodes_that_enter_their_handlers_and_features_group_them():
    graph = graph_of(GO)
    assert graph.entrypoints == 4 and graph.features >= 3
    kinds = {n.kind for n in graph.nodes.values()}
    assert {"entrypoint", "feature"} <= kinds
    routes = {n.name: n for n in graph.nodes.values() if n.kind == "entrypoint"}
    orders = routes["GET /orders"]
    enters = [e for e in graph.out[orders.id] if e.kind == "enters"]
    assert [e.target for e in enters] == [symbol_id("cmd.shop.listOrders", "cmd/shop/main.go")]
    feature = {n.name: n for n in graph.nodes.values() if n.kind == "feature"}
    assert {"orders", "users", "health", "shop"} <= set(feature)

    def members(name):
        return {
            graph.nodes[e.source].name for e in graph.inc[feature[name].id] if e.kind == "part_of"
        }

    assert {"listOrders", "List", "price"} <= members("orders")
    assert "platform" in feature and "Log" in members(
        "platform"
    )  # reached by three of the four groups
    assert all(e.basis == "derived" for e in graph.inc[feature["orders"].id])


def test_the_feature_query_lists_features_and_describes_one_with_entrypoints_and_outside_calls():
    graph = graph_of(GO)
    listed = queries.feature(graph, None, BUDGET)
    assert listed.summary["features"] >= 3 and listed.summary["entrypoints"] == 4
    assert next(g.key for g in listed.groups) in {"orders", "users", "platform", "shop", "health"}
    orders = next(n for n in listed.nodes if n.name == "orders")
    card = queries.feature(graph, orders.id, BUDGET)
    assert card.summary["entrypoints"] == 1 and card.summary["members"] >= 3
    assert any(n.kind == "entrypoint" and n.name == "GET /orders" for n in card.nodes)
    assert any(g.key.startswith("file:internal/orders/orders.go") for g in card.groups)


def test_the_entrypoint_query_filters_by_kind_and_reports_counts():
    graph = graph_of(GO)
    every = queries.entrypoints(graph, [], BUDGET)
    assert {g.key: g.count for g in every.groups} == {"cli": 1, "http_route": 3}
    routes = queries.entrypoints(graph, ["http_route"], BUDGET)
    assert {n.name for n in routes.nodes if n.kind == "entrypoint"} == {
        "GET /orders",
        "GET /users",
        "GET /health",
    }
    handlers = {n.name for n in routes.nodes if n.kind == "function"}
    assert {"listOrders", "listUsers", "health"} <= handlers


def test_overview_counts_entrypoints_and_features_and_a_non_feature_id_is_refused():
    graph = graph_of(GO)
    overview = queries.overview(graph, BUDGET)
    assert overview.summary["entrypoints"] == 4 and overview.summary["features"] >= 3
    import pytest

    with pytest.raises(queries.UnknownNodeError):
        queries.feature(graph, symbol_id("cmd.shop.health", "cmd/shop/main.go"), BUDGET)
