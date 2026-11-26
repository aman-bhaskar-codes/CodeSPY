# ruff: noqa: E501
"""Choosing part of a patch: unique hunk ids, and a plan with only the chosen hunks that applies like any other."""

import hashlib
import json

from app.contracts.workspace import FileChangeV1
from app.services.agent.tools import tools_for_mode
from app.services.agent.tools.edit_tools import partial_digest, select_hunks

from tests.agent.tools.support import make_context

BIG = "".join(f"line {i}\n" for i in range(1, 61))
OTHER = "alpha\nbeta\ngamma\n"
FILES = {"a.txt": BIG.encode(), "b.txt": OTHER.encode(), "c.txt": b"keep\n"}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def edit(path, data, search, replace):
    return {"path": path, "expected_hash": sha(data), "search": search, "replace": replace}


async def planned(ctx):
    parsed = tools_for_mode("act").parse(
        "apply_patch",
        json.dumps(
            {
                "edits": [
                    edit("a.txt", FILES["a.txt"], "line 3\n", "LINE 3\n"),
                    edit("a.txt", FILES["a.txt"], "line 30\n", "LINE 30\n"),
                    edit("a.txt", FILES["a.txt"], "line 55\n", "LINE 55\n"),
                    edit("b.txt", FILES["b.txt"], "beta\n", "BETA\n"),
                ]
            }
        ),
    )
    assert isinstance(parsed, tuple), parsed
    tool, args = parsed
    plan = await tool.prepare(ctx, args)
    assert not hasattr(plan, "status"), plan
    return tool, plan


async def test_every_hunk_of_a_patch_has_its_own_id_across_files():
    ctx, _ = await make_context(files=FILES)
    _, plan = await planned(ctx)
    ids = [h.hunk_id for f in plan.files for h in f.hunks]
    assert ids == ["h1", "h2", "h3", "h4"]
    assert [f.path for f in plan.files] == ["a.txt", "b.txt"]


async def test_choosing_every_hunk_gives_the_plan_itself():
    ctx, _ = await make_context(files=FILES)
    _, plan = await planned(ctx)
    assert await select_hunks(ctx, plan, ["h1", "h2", "h3", "h4"]) is plan
    assert await select_hunks(ctx, plan, ["h1", "h2", "h3", "h4", "nope"]) is plan


async def test_choosing_nothing_real_gives_no_plan():
    ctx, _ = await make_context(files=FILES)
    _, plan = await planned(ctx)
    assert await select_hunks(ctx, plan, []) is None
    assert await select_hunks(ctx, plan, ["h99"]) is None


async def test_a_subset_changes_only_those_hunks_and_leaves_the_rest_as_they_were():
    ctx, _ = await make_context(files=FILES)
    tool, plan = await planned(ctx)
    reduced = await select_hunks(ctx, plan, ["h1", "h3"])
    assert reduced is not None
    assert [(f.path, [h.hunk_id for h in f.hunks]) for f in reduced.files] == [
        ("a.txt", ["h1", "h3"])
    ]
    result = await tool.apply(ctx, reduced)
    assert result.status == "ok"
    text = (await ctx.sandbox.read_bytes(ctx.handle, "a.txt")).decode()
    assert "LINE 3\n" in text and "LINE 55\n" in text
    assert "LINE 30" not in text and "line 30\n" in text  # the middle hunk was left out
    assert (await ctx.sandbox.read_bytes(ctx.handle, "b.txt")).decode() == OTHER  # b.txt untouched


async def test_a_whole_other_file_can_be_chosen_without_the_first():
    ctx, _ = await make_context(files=FILES)
    tool, plan = await planned(ctx)
    reduced = await select_hunks(ctx, plan, ["h4"])
    assert reduced is not None and [f.path for f in reduced.files] == ["b.txt"]
    assert (await tool.apply(ctx, reduced)).status == "ok"
    assert (await ctx.sandbox.read_bytes(ctx.handle, "b.txt")).decode() == "alpha\nBETA\ngamma\n"
    assert (await ctx.sandbox.read_bytes(ctx.handle, "a.txt")) == FILES["a.txt"]


async def test_the_reduced_plan_counts_and_previews_only_what_it_applies():
    ctx, _ = await make_context(files=FILES)
    _, plan = await planned(ctx)
    reduced = await select_hunks(ctx, plan, ["h2"])
    assert reduced is not None
    [file] = reduced.files
    assert (file.added, file.removed) == (1, 1)
    assert (
        "LINE 30" in reduced.preview
        and "LINE 3\n" not in reduced.preview
        and "BETA" not in reduced.preview
    )
    assert reduced.digest != plan.digest


async def test_a_file_that_changed_since_the_plan_makes_the_selection_stale():
    ctx, _ = await make_context(files=FILES)
    _, plan = await planned(ctx)
    await ctx.sandbox.write_files(
        ctx.handle,
        (
            FileChangeV1(
                op="write", path="a.txt", content=b"changed\n", expected_hash=sha(FILES["a.txt"])
            ),
        ),
    )
    assert await select_hunks(ctx, plan, ["h1"]) is None


def test_a_partial_request_never_shares_a_digest_with_the_whole_one():
    assert partial_digest("d", ["h1", "h2"]) == partial_digest("d", ["h2", "h1", "h1"])
    assert partial_digest("d", ["h1"]) != partial_digest("d", ["h1", "h2"])
    assert partial_digest("d", ["h1"]) != "d"
