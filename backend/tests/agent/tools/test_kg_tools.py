# ruff: noqa: E501
"""The graph tools: contracts, output shape and caps, the descriptions the model reads, and failure modes."""

from uuid import uuid4

from app.contracts.knowledge_graph import KgBudgetV1
from app.domain.errors import ScopeViolation
from app.services.agent.tools.base import ToolContext
from app.services.agent.tools.kg_tools import graph_tools
from app.services.agent.tools.ports import EvidenceView
from app.services.knowledge_graph import queries
from app.services.knowledge_graph.ids import symbol_id
from app.services.knowledge_graph.service import KnowledgeGraphService, NoPublishedGraphError

from tests.knowledge_graph.support import sample

F = symbol_id("pkg.a.f", "pkg/a.py")
G = symbol_id("pkg.b.g", "pkg/b.py")
TEST_F = symbol_id("tests.test_a.test_f", "tests/test_a.py")


class FakeGraph:
    def __init__(self, graph=None, error=None, evidence=None):
        self.graph = graph or sample()[0]
        self.error, self._evidence = error, evidence
        self.service = KnowledgeGraphService(None)  # type: ignore[arg-type]

    async def query(self, query):
        if self.error:
            raise self.error
        try:
            return self.service.run_query(self.graph, query, KgBudgetV1()).model_copy(
                update={"source": "facts"}
            )
        except queries.UnknownNodeError:
            raise ScopeViolation("graph node unavailable") from None

    async def evidence(self, evidence_id):
        return self._evidence


def ctx(graph=None):
    return ToolContext(sandbox=None, handle=None, graph=graph)  # type: ignore[arg-type]


def tool(name):
    return next(t for t in graph_tools() if t.name == name)


async def run(name, graph, **args):
    t = tool(name)
    return await t.run(ctx(graph), t.args_model(**args))


async def test_search_lists_declarations_with_ids_and_a_citable_range():
    result = await run("kg_search", FakeGraph(), query="f")
    assert result.status == "ok" and "[from the file facts]" in result.content
    assert f"id={F}" in result.content and "pkg/a.py:9" in result.content
    assert result.evidence and result.evidence[0].provenance.path
    none = await run("kg_search", FakeGraph(), query="zzz")
    assert "no declaration matches" in none.content


async def test_symbol_shows_callers_callees_and_the_tests_that_reach_it():
    result = await run("kg_symbol", FakeGraph(), id=F)
    text = result.content
    assert "callers:" in text and "test_f" in text and "tests: test_f" in text
    assert "callees:" in text and "pkg.b.g" in text
    assert "~pkg.b.h" in text or "?pkg.b.h" in text  # a guessed or ambiguous callee is marked


async def test_neighbors_is_an_indented_tree_with_resolution_marks():
    result = await run(
        "kg_neighbors", FakeGraph(), id=TEST_F, edge_kinds=["calls"], direction="out", depth=2
    )
    lines = result.content.splitlines()
    assert any(ln.startswith("  → calls") and "pkg.a.f" in ln for ln in lines)
    assert any(ln.startswith("    → calls") and "pkg.b.g" in ln for ln in lines)  # one level deeper
    assert any("calls?" in ln or "calls~" in ln for ln in lines)  # the ambiguous h


async def test_path_prints_each_hop_with_its_location():
    result = await run("kg_path", FakeGraph(), source=TEST_F, target=G)
    assert "-calls@tests/test_a.py:" in result.content and "-calls@pkg/a.py:" in result.content
    nothing = await run("kg_path", FakeGraph(), source=G, target=TEST_F)
    assert "no path" in nothing.content


async def test_impact_groups_by_file_and_lists_tests():
    result = await run("kg_impact", FakeGraph(), id=G)
    assert (
        "affected: 2 declarations in 2 files" in result.content
        and "tests: test_f" in result.content
    )
    assert "pkg/a.py:" in result.content


async def test_overview_states_languages_packages_hubs_and_rates():
    result = await run("arch_overview", FakeGraph())
    for needle in (
        "languages: python",
        "packages:",
        "calls: 4 sites",
        "entrypoints: 0; features: 0",
        "hubs (most connected):",
    ):
        assert needle in result.content


async def test_output_is_capped_and_says_how_to_narrow():
    from tests.knowledge_graph.support import Builder

    b = Builder()
    module = b.node("m", "module", "x/m.py", "x.m")
    for i in range(400):
        fn = b.node(
            f"f{i}",
            "function",
            f"x/very_long_directory_name_{i}/module_{i}.py",
            f"x.very_long_name_{i}",
        )
        b.child(module, fn)
    result = await run("kg_search", FakeGraph(b.graph()), query="very_long", limit=30)
    assert len(result.content.encode()) <= 9 * 1024
    big = await run(
        "kg_neighbors", FakeGraph(b.graph()), id="mod:x/m.py", edge_kinds=["contains"], depth=1
    )
    assert (
        big.status == "partial"
        and "more lines not shown" in big.content
        and "Lower depth" in big.content
    )
    assert len(big.content.encode()) <= 8 * 1024 + 400


async def test_missing_graph_unknown_node_and_no_analysis_are_results_not_crashes():
    off = await run("kg_search", None, query="x")
    assert off.status == "unavailable" and off.error_code == "no_graph"
    unknown = await run("kg_symbol", FakeGraph(), id="sym:nope@x.py")
    assert (
        unknown.status == "invalid"
        and unknown.error_code == "unknown_node"
        and "kg_search" in unknown.content
    )
    none = await run("kg_search", FakeGraph(error=NoPublishedGraphError("s")), query="x")
    assert none.status == "unavailable" and "grep" in none.content


async def test_evidence_get_reads_a_stored_record_and_a_source_range():
    record = uuid4()
    view = EvidenceView(
        record,
        "codespy-structure 1",
        "analyze_structure",
        "observed",
        "complete",
        ("syntax only",),
        "pkg/a.py",
        3,
        5,
    )
    found = await run("evidence_get", FakeGraph(evidence=view), id=f"ev-{record}")
    assert (
        "basis: observed" in found.content
        and "pkg/a.py:3-5" in found.content
        and "limitation: syntax only" in found.content
    )
    span = await run("evidence_get", FakeGraph(), id="pkg/a.py:3-5")
    assert "lines 3-5" in span.content and span.evidence[0].provenance.start_line == 3
    missing = await run("evidence_get", FakeGraph(evidence=None), id=f"ev-{uuid4()}")
    assert missing.error_code == "unknown_evidence"
    assert (await run("evidence_get", FakeGraph(), id="nonsense")).error_code == "bad_evidence_id"


def test_every_description_states_purpose_when_to_use_it_instead_of_grep_arguments_and_limits():
    for t in graph_tools():
        d = t.description
        assert len(d) >= 120, t.name
        assert t.tool_class == "read", t.name
    needs = {
        "kg_search": ("instead of grep", "query", "limit"),
        "kg_symbol": ("instead of reading", "id"),
        "kg_neighbors": ("without reading", "depth", "200 nodes"),
        "kg_path": ("instead of reading", "source", "target", "8 hops"),
        "kg_impact": ("instead of grepping", "BEFORE", "500 nodes"),
        "arch_overview": ("FIRST", "No arguments"),
        "kg_feature": ("instead of browsing", "entrypoints=true", "300 members"),
        "evidence_get": ("trust", "ev-<uuid>"),
    }
    for name, words in needs.items():
        for w in words:
            assert w in tool(name).description, (name, w)


def test_the_tools_are_offered_only_when_a_graph_is_wired_and_in_both_modes():
    from app.services.agent.tools import tools_for_mode

    names = {s.name for s in tools_for_mode("act").specs()}
    assert not (names & {t.name for t in graph_tools()})
    for mode in ("plan", "act"):
        with_graph = {s.name for s in tools_for_mode(mode, graph=True).specs()}
        assert {t.name for t in graph_tools()} <= with_graph
        assert "grep" in with_graph and "read_file" in with_graph


async def test_kg_feature_lists_features_describes_one_and_lists_every_entrypoint():
    from uuid import uuid4

    from app.analyzers.graph.build import FileEntry
    from app.services.knowledge_graph.facts_source import build_from_facts

    from tests.ast_facts.test_call_sites import facts_for
    from tests.knowledge_graph.test_features import GO

    entries = [
        FileEntry(f.file_id, p, lang, f)
        for p, (lang, src) in GO.items()
        for f in [facts_for(p, lang, src)]
    ]
    port = FakeGraph(build_from_facts(uuid4(), entries, list(GO)))
    listing = await run("kg_feature", port)
    assert (
        "features," in listing.content
        and "orders:" in listing.content
        and "(shared infrastructure)" in listing.content
    )
    feature_id = next(
        line.split("id=")[1]
        for line in listing.content.splitlines()
        if line.strip().startswith("orders:")
    )
    card = await run("kg_feature", port, id=feature_id)
    assert "entrypoint GET /orders" in card.content and "internal/orders/orders.go" in card.content
    every = await run("kg_feature", port, entrypoints=True)
    assert "http_route: 3" in every.content and "cli: 1" in every.content
    assert "http_route GET /orders" in every.content and "-> cmd.shop.listOrders" in every.content
    assert every.status == "ok" and every.evidence


async def test_arch_overview_can_add_a_ranked_map_tilted_to_a_focus():
    from uuid import uuid4

    from app.analyzers.graph.build import FileEntry
    from app.services.knowledge_graph.facts_source import build_from_facts

    from tests.ast_facts.test_call_sites import facts_for
    from tests.knowledge_graph.test_features import GO

    entries = [
        FileEntry(f.file_id, p, lang, f)
        for p, (lang, src) in GO.items()
        for f in [facts_for(p, lang, src)]
    ]
    port = FakeGraph(build_from_facts(uuid4(), entries, list(GO)))
    plain = await run("arch_overview", port)
    assert "repo map" not in plain.content  # off unless asked for
    mapped = await run("arch_overview", port, map_tokens=600, focus="internal/users")
    assert "repo map (about" in mapped.content and "tilted to your focus" in mapped.content
    assert (
        "internal/infra/infra.go" in mapped.content and "function Log(m: string)" in mapped.content
    )
    assert len(mapped.content.encode()) <= 9 * 1024
