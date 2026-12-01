# ruff: noqa: E501
"""The session's edits over the published graph: refreshed, removed, stale, isolated, never touching the base."""

import os
from hashlib import sha256
from uuid import uuid4

import pytest
from app.analyzers.facts import extract_facts
from app.analyzers.graph.build import FileEntry
from app.contracts.knowledge_graph import KgBudgetV1, KgSearchQueryV1
from app.contracts.structure import AnalysisBudget
from app.services.knowledge_graph import queries
from app.services.knowledge_graph.facts_source import build_from_facts
from app.services.knowledge_graph.ids import symbol_id
from app.services.knowledge_graph.overlay import (
    apply_overlay,
    isolated_extractor,
    mark_stale,
    overlay_graph,
)

from tests.ast_facts.test_call_sites import facts_for
from tests.knowledge_graph.test_features import GO
from tests.knowledge_graph.test_service import JS_FILES, facts_published  # noqa: F401

BUDGET = KgBudgetV1()
RUN = uuid4()


def entries_of(files):
    return [
        FileEntry(f.file_id, p, lang, f)
        for p, (lang, src) in files.items()
        for f in [facts_for(p, lang, src)]
    ]


class Files:
    """A workspace as a dictionary: what the read function and the extractor see."""

    def __init__(self, files):
        self.files = dict(files)
        self.reads = []

    async def read(self, path):
        self.reads.append(path)
        return self.files.get(path)


async def in_process(unit):
    return extract_facts(unit, AnalysisBudget(wall_seconds=60.0, max_syntax_nodes=10**7))


BASE = {
    "lib/db.js": ("javascript", "function find(id) { return id; }\nmodule.exports = { find };\n"),
    "lib/svc.js": (
        "javascript",
        "const db = require('./db');\nfunction load(id) {\n  return db.find(id);\n}\nmodule.exports = { load };\n",
    ),
}


def names(graph):
    return {n.name for n in graph.nodes.values() if n.kind in {"function", "method", "class"}}


async def test_a_changed_file_shows_its_new_declarations_and_calls_and_loses_the_ones_removed():
    base = entries_of(BASE)
    ws = Files(
        {
            "lib/db.js": b"function findAll(id) { return [id]; }\nfunction find(id) { return findAll(id)[0]; }\nmodule.exports = { find, findAll };\n"
        }
    )
    graph, state = await overlay_graph(
        RUN, base, list(BASE), [], {"lib/db.js": "M"}, ws.read, in_process
    )
    assert (
        names(graph) == {"find", "findAll", "load"}
        and state.modified == {"lib/db.js"}
        and state.refreshed == 1
    )
    new = next(n for n in graph.nodes.values() if n.name == "findAll")
    assert new.properties["overlay"] == "modified" and not new.stale
    calls = {
        (graph.nodes[e.source].name, graph.nodes[e.target].name)
        for e in graph.edges
        if e.kind == "calls" and e.target in graph.nodes
    }
    assert ("find", "findAll") in calls and (
        "load",
        "find",
    ) in calls  # new code and old code resolve against each other
    assert (
        graph.overlay_refreshed == 1
        and queries.overview(graph, BUDGET).summary["session_files_refreshed"] == 1
    )


async def test_an_added_file_appears_and_a_deleted_file_disappears_with_its_edges():
    base = entries_of(BASE)
    ws = Files({"lib/extra.js": b"function extra() { return 1; }\nmodule.exports = { extra };\n"})
    graph, state = await overlay_graph(
        RUN, base, list(BASE), [], {"lib/extra.js": "A", "lib/svc.js": "D"}, ws.read, in_process
    )
    assert state.added == {"lib/extra.js"} and state.removed == {"lib/svc.js"}
    assert names(graph) == {"find", "extra"}
    assert not any(n.file_path == "lib/svc.js" for n in graph.nodes.values())
    assert all(e.source in graph.nodes and e.target in graph.nodes for e in graph.edges)
    extra = next(n for n in graph.nodes.values() if n.name == "extra")
    assert extra.properties["overlay"] == "added"


async def test_what_cannot_be_refreshed_stays_as_it_was_and_says_it_is_stale():
    base = entries_of(BASE)
    # more changed files than the limit allows: the second keeps its old nodes, marked stale
    ws = Files({"lib/db.js": b"function renamed() {}\n", "lib/svc.js": b"function other() {}\n"})
    graph, state = await overlay_graph(
        RUN,
        base,
        list(BASE),
        [],
        {"lib/db.js": "M", "lib/svc.js": "M"},
        ws.read,
        in_process,
        limit=1,
    )
    assert state.modified == {"lib/db.js"} and state.stale == {"lib/svc.js"}
    assert "renamed" in names(graph) and "find" not in names(graph)
    load = next(n for n in graph.nodes.values() if n.name == "load")
    assert load.stale and "other" not in names(graph)  # old facts kept, flagged

    # an unreadable file and a failing extraction are stale too
    async def failing(unit):
        raise ValueError("analyzer_output_invalid")

    graph2, state2 = await overlay_graph(
        RUN, base, list(BASE), [], {"lib/db.js": "M"}, Files({"lib/db.js": b"x"}).read, failing
    )
    assert (
        state2.stale == {"lib/db.js"}
        and next(n for n in graph2.nodes.values() if n.name == "find").stale
    )
    _, state3 = await overlay_graph(
        RUN, base, list(BASE), [], {"lib/db.js": "M"}, Files({}).read, in_process
    )
    assert state3.stale == {"lib/db.js"}


async def test_files_that_are_not_source_are_ignored_and_the_base_is_never_modified():
    base = entries_of(BASE)
    before = [(e.path, e.facts.facts_sha256()) for e in base]
    ws = Files({"README.md": b"# notes\n", "lib/db.js": b"function find() { return 2; }\n"})
    _, state = await overlay_graph(
        RUN, base, list(BASE), [], {"README.md": "A", "lib/db.js": "M"}, ws.read, in_process
    )
    assert state.ignored == {"README.md"} and "README.md" not in ws.reads
    assert [
        (e.path, e.facts.facts_sha256()) for e in base
    ] == before  # the published facts are untouched
    untouched = build_from_facts(RUN, base, list(BASE))
    assert names(untouched) == {"find", "load"}


async def test_the_same_workspace_gives_the_same_graph():
    base = entries_of(BASE)
    ws = Files({"lib/db.js": b"function a() {}\nfunction b() { a(); }\n"})
    first, _ = await overlay_graph(
        RUN, base, list(BASE), [], {"lib/db.js": "M"}, ws.read, in_process
    )
    second, _ = await overlay_graph(
        RUN, base, list(BASE), [], {"lib/db.js": "M"}, ws.read, in_process
    )
    assert sorted(first.nodes) == sorted(second.nodes)
    assert [(e.source, e.target, e.kind) for e in first.edges] == [
        (e.source, e.target, e.kind) for e in second.edges
    ]


async def test_the_overlay_reads_only_what_changed():
    base = entries_of(BASE)
    ws = Files({"lib/db.js": b"function find() {}\n"})
    await apply_overlay(RUN, base, list(BASE), {"lib/db.js": "M"}, ws.read, in_process)
    assert ws.reads == ["lib/db.js"]


def test_a_structural_graph_is_marked_stale_without_changing_the_published_one():
    graph = build_from_facts(RUN, entries_of(GO), list(GO))
    marked = mark_stale(graph, {"internal/infra/infra.go": "M"})
    log = next(n for n in marked.nodes.values() if n.name == "Log")
    assert log.stale and marked.overlay_stale == 1
    assert not next(
        n for n in graph.nodes.values() if n.name == "Log"
    ).stale  # the original is not touched


async def test_the_real_isolated_extractor_reads_a_file_in_a_separate_process(monkeypatch):
    import app

    monkeypatch.setenv("PYTHONPATH", str(os.path.dirname(os.path.dirname(app.__file__))))
    data = b"package util\n\nfunc Tick() {}\n"
    from app.contracts.structure import SourceUnitV1

    unit = SourceUnitV1(
        file_id=uuid4(),
        path="pkg/util/util.go",
        sha256=sha256(data).hexdigest(),
        data=data,
        language="go",
    )
    facts = await isolated_extractor(unit)
    assert [s.name for s in facts.symbols] == ["Tick"] and facts.file_id == unit.file_id
    assert KgSearchQueryV1 and symbol_id and pytest
