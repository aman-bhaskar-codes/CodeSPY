"""Keeping a long session inside the model's context budget.

The loop rebuilds the conversation for the model at every step. Left alone it only grows, so before
a request goes out it is trimmed in three stages, oldest first, until it fits:

1. Old tool results are cut to a short head; the call that made them stays, and the tool can be
   called again for the whole result.
2. Old exchanges (a model turn and its tool results) become one line each: what was called and how
   it ended.
3. If that is still too much, the oldest lines are dropped and counted.

Always kept as they were: every message of the person, the last few exchanges, a plan the agent
proposed, and any tool call that has no result yet. A tool call is never separated
from its result. The same input always gives the same output, so a rebuilt request equals the one
a replayed step saw.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass

from app.ports.agent_model import ModelMessage

CHARS_PER_TOKEN = 4
#: Estimated tokens of conversation a request may carry, by model profile.
BUDGETS: dict[str, int] = {"agent": 100_000, "fast": 60_000, "deep": 150_000}
RECENT_GROUPS = 8
STUB_HEAD_CHARS = 300
STUB_MIN_CHARS = 600
LINE_CHARS = 160
NOTE = (
    "[Earlier steps of this session, condensed. Read the files again if you need their contents.]\n"
)


@dataclass(frozen=True)
class Compaction:
    tokens_before: int
    tokens_after: int
    stubbed_results: int = 0
    condensed_exchanges: int = 0
    dropped_lines: int = 0

    @property
    def changed(self) -> bool:
        return self.tokens_after != self.tokens_before


def estimate(messages: Sequence[ModelMessage]) -> int:
    chars = 0
    for m in messages:
        chars += len(m.text) + 8
        for call in m.tool_calls:
            chars += len(call.name) + len(call.arguments_json) + 8
    return chars // CHARS_PER_TOKEN


def budget_for(profile: str) -> int:
    return BUDGETS.get(profile, BUDGETS["agent"])


def _groups(messages: Sequence[ModelMessage]) -> list[list[int]]:
    """Indexes grouped so that a model turn and the results of its calls stay together."""
    groups: list[list[int]] = []
    i = 0
    while i < len(messages):
        group = [i]
        if messages[i].role == "assistant" and messages[i].tool_calls:
            wanted = {c.id for c in messages[i].tool_calls}
            j = i + 1
            while (
                j < len(messages)
                and messages[j].role == "tool"
                and messages[j].tool_call_id in wanted
            ):
                group.append(j)
                j += 1
            i = j
        else:
            i += 1
        groups.append(group)
    return groups


def _args_line(arguments_json: str) -> str:
    try:
        args = json.loads(arguments_json)
    except ValueError:
        return ""
    if not isinstance(args, dict):
        return ""
    pieces = []
    for key in ("path", "pattern", "query", "argv", "shell", "runner"):
        if key in args:
            pieces.append(f"{key}={str(args[key])[:60]}")
    return ", ".join(pieces)


def _outcome(text: str) -> str:
    return text[1 : text.index("]")] if text.startswith("[") and "]" in text[:30] else "ok"


def _line(group: list[int], messages: Sequence[ModelMessage]) -> str:
    head = messages[group[0]]
    results = {messages[k].tool_call_id: messages[k].text for k in group[1:]}
    parts = []
    for call in head.tool_calls:
        outcome = _outcome(results[call.id]) if call.id in results else "no result"
        parts.append(f"{call.name}({_args_line(call.arguments_json)}) -> {outcome}")
    said = head.text.strip().replace("\n", " ")[:LINE_CHARS]
    return ("; ".join(parts) + (f" | {said}" if said else ""))[: LINE_CHARS * 2]


def compact(
    messages: Sequence[ModelMessage], budget_tokens: int
) -> tuple[tuple[ModelMessage, ...], Compaction]:
    before = estimate(messages)
    if before <= budget_tokens:
        return tuple(messages), Compaction(before, before)
    msgs = list(messages)
    first_user = next((i for i, m in enumerate(msgs) if m.role == "user"), -1)
    groups = _groups(msgs)
    # The last few exchanges are the recent window and are never touched. The person's own
    # messages are never condensed: only the agent's exchanges are.
    recent = {g[0] for g in groups[-RECENT_GROUPS:]}

    def protected(group: list[int]) -> bool:
        if group[0] in recent or group[0] == first_user:
            return True
        head = msgs[group[0]]
        if any(c.name == "propose_plan" for c in head.tool_calls):
            return True  # the plan that may still be open
        answered = {msgs[k].tool_call_id for k in group[1:]}
        return any(c.id not in answered for c in head.tool_calls)

    # Stage 1: cut the bodies of old tool results.
    stubbed = 0
    for group in groups:
        if protected(group):
            continue
        for k in group[1:]:
            text = msgs[k].text
            if len(text) > STUB_MIN_CHARS:
                cut = len(text) - STUB_HEAD_CHARS
                msgs[k] = ModelMessage(
                    "tool",
                    text=f"{text[:STUB_HEAD_CHARS]}\n[{cut} more characters left out; "
                    "call the tool again for the whole result]",
                    tool_call_id=msgs[k].tool_call_id,
                )
                stubbed += 1
    if estimate(msgs) <= budget_tokens:
        return tuple(msgs), Compaction(before, estimate(msgs), stubbed)

    # Stage 2: old exchanges become one line each, gathered in a single note.
    lines: list[str] = []
    gone: set[int] = set()
    first_condensed = -1
    condensed = 0
    for group in groups:
        if protected(group) or msgs[group[0]].role != "assistant":
            continue
        if first_condensed < 0:
            first_condensed = group[0]
        lines.append(_line(group, msgs))
        gone.update(group)
        condensed += 1

    def assemble(kept: list[str], dropped: int) -> list[ModelMessage]:
        out: list[ModelMessage] = []
        for i, m in enumerate(msgs):
            if i == first_condensed:
                notes = ([f"({dropped} earlier steps left out)"] if dropped else []) + kept
                out.append(ModelMessage("user", text=NOTE + "\n".join(f"- {n}" for n in notes)))
            elif i not in gone:
                out.append(m)
        return out

    dropped = 0
    result = assemble(lines, dropped)
    while estimate(result) > budget_tokens and lines:
        # Stage 3: the oldest lines go first.
        lines.pop(0)
        dropped += 1
        result = assemble(lines, dropped)
    return tuple(result), Compaction(before, estimate(result), stubbed, condensed, dropped)
