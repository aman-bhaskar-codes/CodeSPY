import json

import httpx
import pytest
from app.adapters.model.ollama_agent import OllamaAgentModel
from app.ports.agent_model import (
    Finished,
    ModelMessage,
    ModelRequest,
    ModelToolCall,
    ModelUnavailable,
    TextDelta,
    ToolCallRequested,
)


async def test_ollama_replays_tool_results_over_loopback():
    def respond(request):
        assert str(request.url) == "http://127.0.0.1:11434/api/chat"
        assert "authorization" not in request.headers
        body = json.loads(request.content)
        assert body["messages"][-1] == {"role": "tool", "tool_name": "lookup", "content": "result"}
        return httpx.Response(
            200,
            json={
                "done": True,
                "message": {
                    "content": "Found it.",
                    "tool_calls": [{"function": {"name": "lookup", "arguments": {"key": "a"}}}],
                },
                "prompt_eval_count": 5,
                "eval_count": 3,
            },
        )

    adapter = OllamaAgentModel("local-model", transport=httpx.MockTransport(respond))
    try:
        request = ModelRequest(
            "Use the evidence.",
            (
                ModelMessage("assistant", tool_calls=(ModelToolCall("c1", "lookup", "{}"),)),
                ModelMessage("tool", "result", tool_call_id="c1"),
            ),
            (),
        )
        text, tool, finished = [event async for event in adapter.stream(request)]
        assert text == TextDelta("Found it.")
        assert isinstance(tool, ToolCallRequested) and json.loads(tool.call.arguments_json) == {
            "key": "a"
        }
        assert isinstance(finished, Finished) and finished.stop_reason == "tool_use"
        assert finished.usage.cost_micros == 0
    finally:
        await adapter.aclose()


async def test_ollama_rejects_a_redirect_to_a_cloud_endpoint():
    requests = []

    def redirect(request):
        requests.append(request.url.host)
        return httpx.Response(307, headers={"Location": "https://example.com/api/chat"})

    adapter = OllamaAgentModel("local-model", transport=httpx.MockTransport(redirect))
    try:
        with pytest.raises(ModelUnavailable, match="ollama_unavailable"):
            _ = [event async for event in adapter.stream(ModelRequest("", (), ()))]
        assert requests == ["127.0.0.1"]
    finally:
        await adapter.aclose()
