# ruff: noqa: E501
"""A reverse-engineering session cites what it found, and the server checks each citation against the code."""

import json

from .support import ScriptedTurn, build_world, call


def claim(call_id: str, **args):
    return call(call_id, "cite_claim", **args)


async def test_claims_are_checked_against_the_cited_lines(factory, tmp_path):
    turns = [
        ScriptedTurn(
            text="Reading the entry point.",
            tool_calls=[call("r1", "read_file", path="src/app.py")],
        ),
        ScriptedTurn(
            text="Citing what I found.",
            tool_calls=[
                claim(
                    "c1",
                    text="main returns the constant 1",
                    path="src/app.py",
                    start_line=1,
                    end_line=2,
                    quote="return   1",
                ),
                claim(
                    "c2",
                    text="main returns 2",
                    path="src/app.py",
                    start_line=1,
                    end_line=2,
                    quote="return 2",
                ),
                claim(
                    "c3",
                    text="there is a main function",
                    kind="inference",
                    path="src/app.py",
                    start_line=1,
                    end_line=1,
                ),
                claim(
                    "c4",
                    text="there is a server",
                    path="src/server.py",
                    start_line=1,
                    end_line=3,
                    quote="def serve",
                ),
            ],
        ),
        ScriptedTurn(text="main returns 1; the other claims did not hold."),
    ]
    world = await build_world(factory, tmp_path, turns, mode="plan")
    await world.say("How does main work?")
    events = await world.events()
    assert await world.status() == "idle"
    assert [e.payload["code"] for e in events if e.type == "error"] == []
    assert "approval.requested" not in [e.type for e in events]

    claims = {
        e.parent.removeprefix("tool_call:"): e.payload for e in events if e.type == "evidence.claim"
    }
    assert {k: v["verifier"] for k, v in claims.items()} == {
        "c1": "verified",  # whitespace in the quote does not matter
        "c2": "contradicted",  # the lines do not say that
        "c3": "unverified",  # a range without a quote proves nothing
        "c4": "contradicted",  # the file does not exist
    }
    assert claims["c1"]["provenance"] == [
        {"kind": "source_range", "path": "src/app.py", "start_line": 1, "end_line": 2}
    ]
    assert claims["c3"]["kind"] == "inference"
    # the answer that follows carries the claims, so the panel shows them under it
    [final] = [e for e in events if e.type == "message.completed"][-1:]
    assert sorted(c["claim_id"] for c in final.payload["claims"]) == sorted(
        v["claim_id"] for v in claims.values()
    )
    # the model is told how each citation fared, so it can correct itself
    answers = {
        m.tool_call_id: m.text
        for m in world.model.requests[-1].messages
        if m.role == "tool" and m.tool_call_id and m.tool_call_id.startswith("c")
    }
    assert answers["c2"].startswith("contradicted") and answers["c1"].startswith("verified")
    assert json.dumps(claims["c2"])  # serialisable as stored


async def test_a_credentials_file_cannot_be_cited(factory, tmp_path):
    turns = [
        ScriptedTurn(
            tool_calls=[
                claim("c1", text="the key is x", path=".env", start_line=1, end_line=1, quote="KEY")
            ]
        ),
        ScriptedTurn(text="Refused."),
    ]
    world = await build_world(
        factory, tmp_path, turns, mode="plan", files={".env": b"KEY=abc\n", "a.py": b"x=1\n"}
    )
    await world.say("Cite the key.")
    events = await world.events()
    assert "evidence.claim" not in [e.type for e in events]
    [done] = [e for e in events if e.type == "tool.call.completed"]
    assert done.payload["status"] == "denied"
