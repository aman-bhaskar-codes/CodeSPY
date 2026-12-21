"""The Gemini adapter for the agent, against a stand-in server: no network, no key of anyone's."""

import json

import httpx
import pytest
from app.adapters.model.gemini_agent import GeminiAgentModel, GeminiPrices, _contents, build_body
from app.ports.agent_model import (
    Finished,
    ModelImage,
    ModelMessage,
    ModelRequest,
    ModelToolCall,
    ModelToolSpec,
    ModelUnavailable,
    TextDelta,
    ToolCallRequested,
)
from pydantic import SecretStr

KEY = "AIza-test-key-not-real"
TOOL = ModelToolSpec(
    "read_file",
    "Read a file",
    {"type": "object", "properties": {"path": {"type": "string"}}, "additionalProperties": False},
)


def sse(*events: dict) -> bytes:
    return b"".join(b"data: " + json.dumps(e).encode() + b"\r\n\r\n" for e in events)


def model(handler, **kw) -> GeminiAgentModel:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return GeminiAgentModel(SecretStr(KEY), client=client, **kw)


async def collect(m: GeminiAgentModel, request: ModelRequest):
    return [event async for event in m.stream(request)]


def ask(**kw) -> ModelRequest:
    base = {
        "system": "be brief",
        "messages": (ModelMessage("user", "hi"),),
        "tools": (TOOL,),
    }
    return ModelRequest(**{**base, **kw})


def test_the_body_carries_system_tools_and_no_thinking_for_a_2_5_model():
    body = build_body(ask(max_tokens=500), "gemini-2.5-flash-lite")
    assert body["systemInstruction"] == {"parts": [{"text": "be brief"}]}
    assert body["generationConfig"] == {
        "maxOutputTokens": 500,
        "thinkingConfig": {"thinkingBudget": 0},
    }
    declaration = body["tools"][0]["functionDeclarations"][0]
    assert declaration["name"] == "read_file"
    assert declaration["parametersJsonSchema"]["additionalProperties"] is False
    assert body["contents"] == [{"role": "user", "parts": [{"text": "hi"}]}]


def test_tool_results_are_paired_with_their_calls_and_grouped():
    messages = (
        ModelMessage("user", "look"),
        ModelMessage(
            "assistant",
            "reading",
            tool_calls=(
                ModelToolCall("a", "read_file", '{"path": "x"}'),
                ModelToolCall("b", "read_file", '{"path": "y"}'),
            ),
        ),
        ModelMessage("tool", "X", tool_call_id="a"),
        ModelMessage("tool", "Y", tool_call_id="b"),
        ModelMessage("user", "thanks"),
    )
    contents = build_body(ask(messages=messages))["contents"]
    assert [c["role"] for c in contents] == ["user", "model", "user"]
    assert contents[1]["parts"][2]["functionCall"] == {"name": "read_file", "args": {"path": "y"}}
    answers = contents[2]["parts"]
    assert [p["functionResponse"]["name"] for p in answers[:2]] == ["read_file", "read_file"]
    assert answers[0]["functionResponse"]["response"] == {"result": "X"}
    assert answers[2] == {"text": "thanks"}  # the next user turn joins the same content


def test_a_tool_result_without_its_call_is_refused():
    with pytest.raises(ValueError):
        build_body(ask(messages=(ModelMessage("tool", "X", tool_call_id="nope"),)))


async def test_text_calls_usage_and_cost_come_out_in_order():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["headers"], seen["body"] = (
            str(request.url),
            request.headers,
            request.content,
        )
        return httpx.Response(
            200,
            content=sse(
                {"candidates": [{"content": {"parts": [{"text": "Let me "}]}}]},
                {"candidates": [{"content": {"parts": [{"text": "look."}]}}]},
                {
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "functionCall": {
                                            "name": "read_file",
                                            "args": {"path": "a.py"},
                                        }
                                    }
                                ]
                            },
                            "finishReason": "STOP",
                        }
                    ],
                    "usageMetadata": {
                        "promptTokenCount": 1000,
                        "candidatesTokenCount": 200,
                        "cachedContentTokenCount": 100,
                    },
                },
            ),
        )

    events = await collect(model(handler, prices=GeminiPrices(1.0, 2.0)), ask(profile="fast"))
    assert [type(e) for e in events] == [TextDelta, TextDelta, ToolCallRequested, Finished]
    assert "".join(e.text for e in events if isinstance(e, TextDelta)) == "Let me look."
    call = events[2].call
    assert call.name == "read_file" and json.loads(call.arguments_json) == {"path": "a.py"}
    done = events[3]
    assert done.stop_reason == "tool_use" and done.model_id == "gemini-3.5-flash-lite"
    assert (done.usage.input_tokens, done.usage.output_tokens, done.usage.cache_read_tokens) == (
        1000,
        200,
        100,
    )
    assert done.usage.cost_micros == 1000 * 1 + 200 * 2
    # The key travels in a header, never in the address or the body.
    assert seen["headers"]["x-goog-api-key"] == KEY
    assert KEY not in seen["url"] and KEY.encode() not in seen["body"]
    assert seen["url"].endswith("gemini-3.5-flash-lite:streamGenerateContent?alt=sse")


async def test_events_split_across_network_chunks_are_reassembled():
    payload = sse(
        {"candidates": [{"content": {"parts": [{"text": "héllo"}]}, "finishReason": "STOP"}]}
    )

    async def chunks():
        for i in range(0, len(payload), 7):
            yield payload[i : i + 7]

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=chunks())

    events = await collect(model(handler), ask())
    assert [e.text for e in events if isinstance(e, TextDelta)] == ["héllo"]
    assert events[-1].stop_reason == "end_turn"


async def test_thought_parts_are_not_shown_and_finish_reasons_map():
    def reply(finish, parts=None, **extra):
        parts = parts or [{"text": "x"}]
        return lambda _: httpx.Response(
            200,
            content=sse(
                {"candidates": [{"content": {"parts": parts}, "finishReason": finish}], **extra}
            ),
        )

    shown = await collect(
        model(reply("STOP", [{"text": "secret thoughts", "thought": True}, {"text": "answer"}])),
        ask(),
    )
    assert [e.text for e in shown if isinstance(e, TextDelta)] == ["answer"]
    assert (await collect(model(reply("MAX_TOKENS")), ask()))[-1].stop_reason == "max_tokens"
    assert (await collect(model(reply("SAFETY")), ask()))[-1].stop_reason == "refusal"
    assert (await collect(model(reply("OTHER")), ask()))[-1].stop_reason == "error"
    blocked = model(
        lambda _: httpx.Response(200, content=sse({"promptFeedback": {"blockReason": "SAFETY"}}))
    )
    assert (await collect(blocked, ask()))[-1].stop_reason == "refusal"


@pytest.mark.parametrize(
    ("status", "code", "retryable"),
    [
        (401, "model_authentication", False),
        (403, "model_authentication", False),
        (429, "model_rate_limited", True),
        (503, "model_unavailable", True),
        (400, "model_request_rejected", False),
    ],
)
async def test_failures_are_reported_without_the_key_or_the_body(status, code, retryable):
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": {"message": f"bad key {KEY}"}})

    with pytest.raises(ModelUnavailable) as raised:
        await collect(model(handler), ask())
    assert (raised.value.code, raised.value.retryable) == (code, retryable)
    assert KEY not in str(raised.value) and KEY not in repr(raised.value)


async def test_a_rejected_request_logs_where_it_went_wrong_and_nothing_else(caplog):
    message = (
        "Invalid JSON payload received. Unknown name 'x' "
        "at 'tools[0].function_declarations[3].parameters': "
        f"your key {KEY} and the prompt text"
    )

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400, json={"error": {"status": "INVALID_ARGUMENT", "message": message}}
        )

    with caplog.at_level("WARNING"), pytest.raises(ModelUnavailable):
        await collect(model(handler), ask())
    logged = " ".join(record.getMessage() for record in caplog.records)
    assert "http 400 INVALID_ARGUMENT at tools[0].function_declarations[3].parameters" in logged
    assert KEY not in logged and "prompt text" not in logged


async def test_transport_trouble_and_in_stream_errors_and_oversize_events():
    def timeout(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    def down(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route")

    for handler, code in ((timeout, "model_timeout"), (down, "model_unreachable")):
        with pytest.raises(ModelUnavailable) as raised:
            await collect(model(handler), ask())
        assert raised.value.code == code and raised.value.retryable

    failed = model(lambda _: httpx.Response(200, content=sse({"error": {"code": 500}})))
    with pytest.raises(ModelUnavailable) as raised:
        await collect(failed, ask())
    assert raised.value.code == "model_error"

    huge = model(lambda _: httpx.Response(200, content=b"data: " + b"x" * (1024 * 1024 + 10)))
    with pytest.raises(ModelUnavailable) as raised:
        await collect(huge, ask())
    assert raised.value.code == "model_response_too_large"


async def test_a_request_that_cannot_be_built_is_not_sent():
    sent = []
    m = model(lambda r: sent.append(r) or httpx.Response(200))
    bad = ask(messages=(ModelMessage("tool", "X", tool_call_id="nope"),))
    with pytest.raises(ModelUnavailable) as raised:
        await collect(m, bad)
    assert raised.value.code == "model_request_invalid" and not raised.value.retryable
    assert sent == []


def test_an_empty_key_is_refused():
    with pytest.raises(ValueError):
        GeminiAgentModel(SecretStr(""))


def test_thinking_follows_the_model_family_and_the_profile():
    low = build_body(ask(profile="agent"), "gemini-3.6-flash")["generationConfig"]
    assert low["thinkingConfig"] == {"thinkingLevel": "low"}
    deep = build_body(ask(profile="deep"), "gemini-3.6-flash")["generationConfig"]
    assert deep["thinkingConfig"] == {"thinkingLevel": "high"}
    # 2.5 Flash can have thinking switched off; 2.5 Pro cannot, so it is left alone
    assert build_body(ask(), "gemini-2.5-flash")["generationConfig"]["thinkingConfig"] == {
        "thinkingBudget": 0
    }
    assert "thinkingConfig" not in build_body(ask(), "gemini-2.5-pro")["generationConfig"]
    assert (
        "thinkingConfig" not in build_body(ask())["generationConfig"]
    )  # no model named: nothing assumed


def test_a_thought_signature_goes_back_with_its_call_exactly_as_it_came_and_only_there():
    call = ModelToolCall("g1", "read_file", '{"path": "a.py"}', provider_state="SIG-opaque==")
    plain = ModelToolCall("g2", "read_file", '{"path": "b.py"}')
    messages = (
        ModelMessage("user", "hi"),
        ModelMessage("assistant", "Looking.", tool_calls=(call, plain)),
        ModelMessage("tool", "A", tool_call_id="g1"),
        ModelMessage("tool", "B", tool_call_id="g2"),
    )
    parts = build_body(ask(messages=messages), "gemini-3.6-flash")["contents"][1]["parts"]
    assert parts[0] == {"text": "Looking."}
    assert parts[1] == {
        "functionCall": {"name": "read_file", "args": {"path": "a.py"}},
        "thoughtSignature": "SIG-opaque==",
    }
    assert "thoughtSignature" not in parts[2]  # a call that had none gets none invented


async def test_the_signature_of_a_call_is_kept_as_its_provider_state():
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=sse(
                {
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "functionCall": {
                                            "name": "read_file",
                                            "args": {"path": "a.py"},
                                        },
                                        "thoughtSignature": "SIG-1",
                                    }
                                ]
                            },
                            "finishReason": "STOP",
                        }
                    ]
                },
                {
                    "candidates": [
                        {
                            "content": {
                                "parts": [{"functionCall": {"name": "read_file", "args": {}}}]
                            }
                        }
                    ]
                },
            ),
        )

    events = await collect(model(handler), ask())
    calls = [e.call for e in events if isinstance(e, ToolCallRequested)]
    assert [c.provider_state for c in calls] == ["SIG-1", None]


def _slept():
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    return waits, sleep


def _ok() -> httpx.Response:
    return httpx.Response(
        200,
        content=sse(
            {
                "candidates": [{"content": {"parts": [{"text": "hi"}]}, "finishReason": "STOP"}],
                "usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 1},
            }
        ),
    )


async def test_a_rate_limit_is_retried_within_the_budget_and_then_answers():
    waits, sleep = _slept()
    answers = iter([httpx.Response(429, headers={"retry-after": "3"}), _ok()])
    events = await collect(model(lambda _: next(answers), sleep=sleep), ask())
    assert [type(e) for e in events] == [TextDelta, Finished] and waits == [3.0]


async def test_retries_stop_at_the_budget_and_the_last_failure_is_reported():
    waits, sleep = _slept()
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(503)

    with pytest.raises(ModelUnavailable) as raised:
        await collect(model(handler, retries=2, sleep=sleep), ask())
    assert raised.value.code == "model_unavailable" and len(calls) == 3 and waits == [1.0, 2.0]


async def test_a_spent_quota_is_not_retried():
    waits, sleep = _slept()
    calls = []
    body = {
        "error": {
            "message": "Quota exceeded",
            "details": [
                {"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}
            ],
        }
    }

    def handler(request):
        calls.append(1)
        return httpx.Response(429, json=body)

    with pytest.raises(ModelUnavailable) as raised:
        await collect(model(handler, sleep=sleep), ask())
    assert (raised.value.code, raised.value.retryable) == ("model_quota_exhausted", False)
    assert len(calls) == 1 and waits == []


async def test_a_tier_with_no_quota_for_the_model_is_not_retried():
    body = {"error": {"message": "Quota exceeded for metric ... limit: 0, model: x"}}
    with pytest.raises(ModelUnavailable) as raised:
        await collect(model(lambda _: httpx.Response(429, json=body)), ask())
    assert raised.value.code == "model_quota_exhausted"


async def test_a_wait_longer_than_the_cap_ends_the_retries():
    waits, sleep = _slept()
    body = {"error": {"details": [{"retryDelay": "55s"}]}}
    with pytest.raises(ModelUnavailable) as raised:
        await collect(model(lambda _: httpx.Response(429, json=body), sleep=sleep), ask())
    assert raised.value.code == "model_rate_limited" and waits == []
    assert raised.value.retry_after == 55.0


async def test_a_failure_after_part_of_an_answer_is_never_retried():
    waits, sleep = _slept()
    calls = []

    def handler(request):
        calls.append(1)
        first = (
            b"data: "
            + json.dumps({"candidates": [{"content": {"parts": [{"text": "half"}]}}]}).encode()
            + b"\r\n\r\n"
        )
        return httpx.Response(200, content=first + sse({"error": {"code": 500}}))

    seen = []
    with pytest.raises(ModelUnavailable):
        async for event in model(handler, sleep=sleep).stream(ask()):
            seen.append(event)
    assert len(calls) == 1 and waits == [] and len(seen) == 1


async def test_a_timeout_is_retried_once_and_reported_as_a_timeout():
    waits, sleep = _slept()

    def timeout(_):
        raise httpx.ReadTimeout("slow")

    with pytest.raises(ModelUnavailable) as raised:
        await collect(model(timeout, retries=1, sleep=sleep), ask())
    assert raised.value.code == "model_timeout" and waits == [1.0]


def test_a_request_never_ends_with_the_models_own_turn():
    messages = (
        ModelMessage("user", "Make a page."),
        ModelMessage("assistant", "I made it."),
    )
    contents = _contents(messages)
    assert [c["role"] for c in contents] == ["user", "model", "user"]
    assert contents[-1]["parts"] == [{"text": "Continue."}]
    # a turn that ends with a tool result already ends with the user role: nothing is added
    call = ModelToolCall("c1", "list_dir", "{}")
    done = (
        ModelMessage("user", "Look."),
        ModelMessage("assistant", "", (call,)),
        ModelMessage("tool", "ok", tool_call_id="c1"),
    )
    assert [c["role"] for c in _contents(done)] == ["user", "model", "user"]


def test_a_review_picture_follows_the_whole_group_of_tool_results():
    calls = (ModelToolCall("a", "read_file", "{}"), ModelToolCall("b", "read_file", "{}"))
    picture = ModelImage("image/jpeg", b"\xff\xd8\xff-jpeg", "the page at 375 by 812 pixels")
    contents = _contents(
        (
            ModelMessage("user", text="look"),
            ModelMessage("assistant", tool_calls=calls),
            ModelMessage("tool", text="one", tool_call_id="a", images=(picture,)),
            ModelMessage("tool", text="two", tool_call_id="b"),
        )
    )
    parts = contents[-1]["parts"]
    assert [next(iter(p)) for p in parts] == [
        "functionResponse",
        "functionResponse",
        "text",
        "inlineData",
    ]
    assert parts[3]["inlineData"]["mimeType"] == "image/jpeg"
    assert "375 by 812" in parts[2]["text"]


def test_a_conversation_without_pictures_is_unchanged():
    contents = _contents(
        (
            ModelMessage("user", text="look"),
            ModelMessage("assistant", tool_calls=(ModelToolCall("a", "read_file", "{}"),)),
            ModelMessage("tool", text="one", tool_call_id="a"),
        )
    )
    assert [next(iter(p)) for p in contents[-1]["parts"]] == ["functionResponse"]
