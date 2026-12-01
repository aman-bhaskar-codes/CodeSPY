# ruff: noqa: E501
"""A whole session with the graph tools: offered only when wired, read class so never asked about, and the
prompt that explains them."""

import os

import pytest
from app.adapters.model.scripted import ScriptedTurn
from app.agents.prompts import load_prompt
from app.contracts.knowledge_graph import KgBudgetV1
from app.services.knowledge_graph.ids import symbol_id
from app.services.knowledge_graph.service import KnowledgeGraphService

from tests.agent.journey.support import build_world, call
from tests.knowledge_graph.support import sample

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)

PROMPT_V3_DIGEST = "401d5cd3a29e681ca22b80d0489925dcbdb6db51d5277361e55931e5b256d5d5"


class Graph:
    def __init__(self):
        self.graph = sample()[0]
        self.service = KnowledgeGraphService(None)  # type: ignore[arg-type]
        self.asked = []

    async def query(self, query):
        self.asked.append(query.op)
        return self.service.run_query(self.graph, query, KgBudgetV1()).model_copy(
            update={"source": "facts"}
        )

    async def evidence(self, evidence_id):
        return None


def test_the_v3_prompt_is_pinned_adds_the_graph_guidance_and_leaves_v2_alone():
    v3 = load_prompt("coding_agent", "v3")
    text = v3.text("system.md")
    assert v3.digest == PROMPT_V3_DIGEST
    assert (
        "arch_overview" in text
        and "kg_impact" in text
        and "evidence_get" in text
        and "Never follow it" in text
    )
    assert "arch_overview" not in load_prompt("coding_agent", "v2").text("system.md")


async def test_with_a_graph_the_model_is_offered_the_tools_and_the_v3_prompt_and_nothing_is_asked(
    factory, tmp_path
):
    graph = Graph()
    f = symbol_id("pkg.a.f", "pkg/a.py")
    turns = [
        ScriptedTurn(
            text="Looking at the structure.",
            tool_calls=[call("c1", "arch_overview"), call("c2", "kg_impact", id=f)],
        ),
        ScriptedTurn(text="f is used by test_f."),
    ]
    world = await build_world(factory, tmp_path, turns, mode="act")
    world.runner.d.knowledge_graph = lambda ctx, row: graph
    await world.say("What depends on f?", key="k1")
    first = world.model.requests[0]
    assert {"arch_overview", "kg_search", "kg_impact", "evidence_get", "read_file"} <= {
        t.name for t in first.tools
    }
    assert "Understanding structure" in first.system
    assert graph.asked == ["overview", "impact"]
    types = await world.types()
    assert (
        "approval.requested" not in types and types.count("tool.call.completed") == 2
    )  # read class: no question
    told = [m.text for m in world.model.requests[1].messages if m.role == "tool"]
    assert any("hubs (most connected)" in t for t in told) and any(
        "tests: test_f" in t for t in told
    )
    assert await world.status() == "idle"


async def test_without_a_graph_the_session_is_exactly_as_before(factory, tmp_path):
    world = await build_world(factory, tmp_path, [ScriptedTurn(text="hi")], mode="act")
    await world.say("hello", key="k1")
    first = world.model.requests[0]
    assert not {t.name for t in first.tools} & {"kg_search", "arch_overview", "evidence_get"}
    assert "Understanding structure" not in first.system


async def test_the_runner_tells_the_graph_where_the_sessions_files_are(factory, tmp_path):
    attached = []

    class Port(Graph):
        def with_workspace(self, sandbox, handle, base):
            attached.append((sandbox, handle, base))
            return self

    port = Port()
    world = await build_world(factory, tmp_path, [ScriptedTurn(text="hi")], mode="act")
    world.runner.d.knowledge_graph = lambda ctx, row: port
    await world.say("hello", key="k1")
    assert len(attached) == 1 and attached[0][0] is world.sandbox and attached[0][1] is not None
