# ruff: noqa: E501
"""The agent's graph follows the session's edits: through BoundGraph and the tools, isolated between sessions."""

import os
from hashlib import sha256

import pytest
from app.contracts.knowledge_graph import KgOverviewQueryV1, KgSearchQueryV1
from app.services.agent.tools.base import ToolContext
from app.services.agent.tools.kg_tools import graph_tools
from app.services.knowledge_graph.agent_port import BoundGraph

from tests.knowledge_graph.test_overlay import in_process
from tests.knowledge_graph.test_service import JS_FILES, facts_published

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)


class Workspace:
    """Just enough of a sandbox: file hashes and bytes."""

    def __init__(self, files):
        self.files = dict(files)

    async def file_hashes(self, handle):
        return {p: sha256(d).hexdigest() for p, d in self.files.items()}

    async def read_bytes(self, handle, path):
        return self.files[path]


class Base:
    def __init__(self, files):
        self._hashes = {p: sha256(d).hexdigest() for p, d in files.items()}

    async def hashes(self):
        return self._hashes

    async def read(self, path):
        return None


async def bound(factory, ctx, spec, workspace):
    port = BoundGraph(factory, ctx, spec.repository_id, spec.snapshot_id, extract=in_process)
    return port.with_workspace(workspace, None, Base(JS_FILES))  # type: ignore[arg-type]


async def test_edits_show_in_the_graph_then_in_the_tools_and_never_in_another_session(
    factory, tmp_path, monkeypatch
):
    ctx, spec = await facts_published(factory, tmp_path, monkeypatch, JS_FILES)
    mine = Workspace(JS_FILES)
    other = Workspace(JS_FILES)
    me, them = await bound(factory, ctx, spec, mine), await bound(factory, ctx, spec, other)

    before = await me.query(KgSearchQueryV1(text="refund"))
    assert before.nodes == []  # nothing yet

    mine.files["lib/svc.js"] = (
        JS_FILES["lib/svc.js"] + b"\nfunction refund(id) { return load(id); }\n"
    )
    mine.files["lib/new.js"] = b"function fresh() { return 1; }\n"
    del mine.files["lib/db.js"]

    found = await me.query(KgSearchQueryV1(text="refund"))
    assert [n.name for n in found.nodes] == ["refund"] and found.nodes[0].properties[
        "overlay"
    ] == "modified"
    assert [n.name for n in (await me.query(KgSearchQueryV1(text="fresh"))).nodes] == ["fresh"]
    assert (await me.query(KgSearchQueryV1(text="find"))).nodes == []  # lib/db.js was deleted
    overview = await me.query(KgOverviewQueryV1())
    assert (
        overview.summary["session_files_refreshed"] == 2
        and overview.summary["session_files_removed"] == 1
    )

    # the tool tells the model what changed and marks the new code
    tool = next(t for t in graph_tools() if t.name == "kg_search")
    shown = await tool.run(
        ToolContext(sandbox=None, handle=None, graph=me), tool.args_model(query="refund")
    )  # type: ignore[arg-type]
    assert "[modified in this session]" in shown.content
    ao = next(t for t in graph_tools() if t.name == "arch_overview")
    summary = await ao.run(ToolContext(sandbox=None, handle=None, graph=me), ao.args_model())  # type: ignore[arg-type]
    assert "this session's edits: 2 files re-read, 1 removed, 0 stale" in summary.content

    # another session of the same repository sees none of it
    assert (await them.query(KgSearchQueryV1(text="refund"))).nodes == []
    assert [n.name for n in (await them.query(KgSearchQueryV1(text="find"))).nodes] == ["find"]
    # and an edit made later is picked up on the next question
    mine.files["lib/svc.js"] += b"\nfunction later() {}\n"
    assert [n.name for n in (await me.query(KgSearchQueryV1(text="later"))).nodes] == ["later"]


async def test_a_session_with_no_edits_gets_the_published_graph_itself(
    factory, tmp_path, monkeypatch
):
    ctx, spec = await facts_published(factory, tmp_path, monkeypatch, JS_FILES)
    quiet = await bound(factory, ctx, spec, Workspace(JS_FILES))
    first = await quiet.query(KgOverviewQueryV1())
    assert (
        first.summary["session_files_refreshed"] == 0 and first.summary["session_files_stale"] == 0
    )
    assert quiet._overlay is None
