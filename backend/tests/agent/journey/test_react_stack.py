"""The React stack: tools offered, the build lands in public/, only a passing build counts."""

import os

import pytest
from app.adapters.model.scripted import ScriptedTurn
from app.services.agent.policy import PolicyV1
from app.services.agent.tools.react_build import BuildResult, BuildStep, ReactBuildUnavailableError

from .support import build_world, call

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)

ALLOW = PolicyV1(auto_apply_edits=True, session_rules=("*",))
PASSED = [
    BuildStep("typecheck", True, ""),
    BuildStep("test", True, "1 test(s) passed"),
    BuildStep("build", True, ""),
]


class Builder:
    def __init__(self, results):
        self.results, self.seen = list(results), []

    async def build(self, files):
        self.seen.append(dict(files))
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def bundle(name: str) -> BuildResult:
    return BuildResult(
        PASSED, passed=1, failed=0,
        dist={"index.html": b"<html>built</html>", f"assets/{name}.js": b"console.log(1)"},
    )  # fmt: skip


async def target(*_):
    return None


async def play(factory, tmp_path, turns, builder, prompt="/build-react Make a counter"):
    world = await build_world(factory, tmp_path, turns, mode="act", policy=ALLOW)
    world.deps.react_builder = builder
    world.deps.preview_target = target
    await world.commands.set_take_over(world.ctx, world.session.id, True)
    await world.say(prompt)
    return world


async def tree(world):
    handle = (
        await world.workspaces.open(
            world.ctx, world.session.id, world.session.repository_id, world.session.snapshot_id
        )
    ).handle
    return handle, dict(await world.sandbox.file_hashes(handle))


def make(call_id, path, text):
    return call(call_id, "create_file", path=path, content=text)


def app():
    return make("a", "src/App.tsx", "export const App = () => null")


async def test_a_react_build_writes_public_and_a_passing_one_ends_the_turn_verified(
    factory, tmp_path
):
    builder = Builder([bundle("one")])
    world = await play(
        factory,
        tmp_path,
        [
            ScriptedTurn(tool_calls=[app(), make("t", "src/App.test.tsx", "// t")]),
            ScriptedTurn(tool_calls=[call("b", "build_react_app")]),
            ScriptedTurn(text="Built."),
        ],
        builder,
    )  # fmt: skip
    first = world.model.requests[0]
    assert {"build_react_app", "start_static_preview"} <= {t.name for t in first.tools}
    assert "React project" in first.system and "build_react_app" in first.system
    assert sorted(builder.seen[0]) == [
        "src/App.test.tsx",
        "src/App.tsx",
    ]  # only the project's sources
    _, files = await tree(world)
    assert "public/index.html" in files and "public/assets/one.js" in files
    errors = [e.payload["code"] for e in await world.events() if e.type == "error"]
    assert errors == []  # the build was the verification


async def test_a_second_build_replaces_the_first_and_removes_its_stale_files(factory, tmp_path):
    builder = Builder([bundle("one"), bundle("two")])
    world = await play(
        factory,
        tmp_path,
        [
            ScriptedTurn(tool_calls=[app()]),
            ScriptedTurn(tool_calls=[call("b1", "build_react_app")]),
            ScriptedTurn(tool_calls=[call("b2", "build_react_app")]),
            ScriptedTurn(text="Built twice."),
        ],
        builder,
    )  # fmt: skip
    _, files = await tree(world)
    assert "public/assets/two.js" in files and "public/assets/one.js" not in files


async def test_a_failing_build_changes_nothing_and_tells_the_model_what_failed(factory, tmp_path):
    failing = BuildResult([BuildStep("typecheck", False, "src/App.tsx(1,1): error TS2322")])
    builder = Builder([failing])
    world = await play(
        factory,
        tmp_path,
        [
            ScriptedTurn(tool_calls=[make("a", "src/App.tsx", "export const App = 1")]),
            ScriptedTurn(tool_calls=[call("b", "build_react_app")]),
            ScriptedTurn(text="It failed."),
            ScriptedTurn(text="It failed."),
            ScriptedTurn(text="It failed."),
        ],
        builder,
    )  # fmt: skip
    _, files = await tree(world)
    assert not [p for p in files if p.startswith("public/")]
    told = [m.text for r in world.model.requests for m in r.messages if m.role == "tool"]
    assert any("typecheck step failed" in text and "TS2322" in text for text in told)
    codes = [e.payload["code"] for e in await world.events() if e.type == "error"]
    assert codes == ["unverified_result"]  # an edit with no passing build stays unverified


async def test_an_unavailable_builder_is_reported_not_crashed(factory, tmp_path):
    builder = Builder([ReactBuildUnavailableError()])
    world = await play(
        factory,
        tmp_path,
        [
            ScriptedTurn(tool_calls=[app()]),
            ScriptedTurn(tool_calls=[call("b", "build_react_app")]),
            ScriptedTurn(text="Could not build."),
            ScriptedTurn(text="Could not build."),
            ScriptedTurn(text="Could not build."),
        ],
        builder,
    )  # fmt: skip
    told = [m.text for r in world.model.requests for m in r.messages if m.role == "tool"]
    assert any("offline builder is not ready" in text for text in told)


async def test_a_build_without_an_app_asks_for_one_and_other_stacks_never_see_the_tool(
    factory, tmp_path
):
    builder = Builder([])
    world = await play(
        factory,
        tmp_path,
        [ScriptedTurn(tool_calls=[call("b", "build_react_app")]), ScriptedTurn(text="ok")],
        builder,
    )  # fmt: skip
    told = [m.text for m in world.model.requests[1].messages if m.role == "tool"]
    assert any("Write src/App.tsx" in text for text in told) and builder.seen == []
    plain = await play(
        factory,
        tmp_path,
        [ScriptedTurn(text="ok")],
        Builder([]),
        prompt="/build-preview Make a page",
    )
    assert "build_react_app" not in {t.name for t in plain.model.requests[0].tools}
    none = await build_world(factory, tmp_path, [ScriptedTurn(text="ok")], mode="act", policy=ALLOW)
    none.deps.preview_target = target
    await none.say("/build-react Make a counter")  # no builder configured: the stack is not offered
    assert "build_react_app" not in {t.name for t in none.model.requests[0].tools}
