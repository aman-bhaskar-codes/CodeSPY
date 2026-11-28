"""Long sessions stay inside the budget without losing what must not be lost."""

from app.ports.agent_model import ModelMessage, ModelToolCall
from app.services.agent.context import budget_for, compact, estimate


def exchange(i: int, size: int = 2000, name: str = "read_file") -> list[ModelMessage]:
    call = ModelToolCall(f"c{i}", name, f'{{"path": "file{i}.py"}}')
    return [
        ModelMessage("assistant", text=f"Looking at file {i}.", tool_calls=(call,)),
        ModelMessage("tool", text="x" * size, tool_call_id=f"c{i}"),
    ]


def conversation(turns: int, size: int = 2000) -> list[ModelMessage]:
    out = [ModelMessage("user", text="Fix the failing test")]
    for i in range(turns):
        out.extend(exchange(i, size))
    out.append(ModelMessage("assistant", text="Done with those."))
    return out


def paired(messages) -> bool:
    """Every tool call has its result right after it, and no result stands alone."""
    ids_asked: list[str] = []
    for i, m in enumerate(messages):
        if m.role == "assistant" and m.tool_calls:
            ids_asked = [c.id for c in m.tool_calls]
            following = [x.tool_call_id for x in messages[i + 1 : i + 1 + len(ids_asked)]]
            if (
                following != ids_asked
                and following[: len(following)] != ids_asked[: len(following)]
            ):
                return False
        if m.role == "tool" and m.tool_call_id not in ids_asked:
            return False
    return True


def test_a_conversation_under_budget_is_left_alone():
    messages = conversation(3, size=100)
    out, report = compact(messages, 100_000)
    assert out == tuple(messages) and not report.changed


def test_old_results_are_cut_before_anything_is_condensed():
    messages = conversation(30, size=2000)  # about 15,000 tokens
    out, report = compact(messages, 12_000)
    assert report.stubbed_results > 0 and report.condensed_exchanges == 0
    assert estimate(out) <= 12_000 and len(out) == len(messages)
    cut = [m for m in out if m.role == "tool" and "left out" in m.text]
    assert cut and all(len(m.text) < 500 for m in cut)
    assert paired(out)


def test_a_200_turn_session_stays_under_the_budget_and_keeps_what_matters():
    messages = [ModelMessage("user", text="Fix the failing test")]
    for i in range(200):
        if i == 50:
            plan = ModelToolCall("plan1", "propose_plan", '{"steps": ["a", "b"]}')
            messages.append(ModelMessage("assistant", text="Plan.", tool_calls=(plan,)))
            messages.append(ModelMessage("tool", text="[pending] waiting", tool_call_id="plan1"))
        messages.extend(exchange(i, 3000))
        if i % 40 == 39:
            messages.append(ModelMessage("user", text=f"Also do thing {i}"))
    pending = ModelToolCall("open1", "run_tests", "{}")
    messages.append(ModelMessage("assistant", text="Running.", tool_calls=(pending,)))
    budget = budget_for("fast")
    out, report = compact(messages, budget)
    assert estimate(out) <= budget and report.changed
    assert out[0].text == "Fix the failing test"  # the first request
    assert any(c.name == "propose_plan" for m in out for c in m.tool_calls)  # the plan
    assert out[-1].tool_calls and out[-1].tool_calls[0].id == "open1"  # the call with no result
    wanted = [f"Also do thing {i}" for i in (39, 79, 119, 159, 199)]
    assert [m.text for m in out if m.role == "user" and "Also do" in m.text] == wanted
    assert list(out[-9:]) == messages[-9:]  # the last exchanges, verbatim
    assert paired(out)


def test_when_even_one_line_per_exchange_is_too_much_the_oldest_are_dropped_and_counted():
    messages = conversation(400, size=50)
    out, report = compact(messages, 3_000)
    assert estimate(out) <= 3_000 and report.dropped_lines > 0
    note = next(m for m in out if m.text.startswith("[Earlier steps"))
    assert "earlier steps left out" in note.text
    assert paired(out)


def test_it_is_deterministic():
    messages = conversation(60, size=1500)
    assert compact(messages, 8_000) == compact(list(messages), 8_000)


def test_the_unknown_profile_gets_the_default_budget():
    assert budget_for("something") == budget_for("agent")


def test_old_exchanges_become_one_line_each_when_cutting_results_is_not_enough():
    messages = conversation(120, size=700)
    out, report = compact(messages, 6_000)
    assert report.condensed_exchanges > 0 and report.dropped_lines == 0
    note = next(m for m in out if m.text.startswith("[Earlier steps"))
    assert "read_file(path=file0.py) -> ok" in note.text
    assert estimate(out) <= 6_000 and paired(out)
