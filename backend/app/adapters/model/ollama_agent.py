"""Agent model adapter for an Ollama daemon on loopback."""

import json
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

import httpx
from app.ports.agent_model import (
    Finished,
    ModelEvent,
    ModelRequest,
    ModelToolCall,
    ModelUnavailable,
    ModelUsage,
    TextDelta,
    ToolCallRequested,
)

MAX_RESPONSE_BYTES = 8 * 1024 * 1024


class OllamaAgentModel:
    def __init__(self, model: str, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.model = model
        self.client = httpx.AsyncClient(
            base_url="http://127.0.0.1:11434",
            trust_env=False,
            follow_redirects=False,
            timeout=120.0,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self.client.aclose()

    async def stream(self, request: ModelRequest) -> AsyncIterator[ModelEvent]:
        messages: list[dict[str, Any]] = [{"role": "system", "content": request.system}]
        names: dict[str, str] = {}
        try:
            for message in request.messages:
                entry: dict[str, Any] = {"role": message.role, "content": message.text}
                if message.tool_calls:
                    calls = []
                    for call in message.tool_calls:
                        names[call.id] = call.name
                        calls.append(
                            {
                                "function": {
                                    "name": call.name,
                                    "arguments": json.loads(call.arguments_json),
                                }
                            }
                        )
                    entry["tool_calls"] = calls
                if message.role == "tool":
                    entry["tool_name"] = names[message.tool_call_id or ""]
                messages.append(entry)
            payload = {
                "model": self.model,
                "messages": messages,
                "stream": False,
                "think": False,
                "options": {"num_predict": request.max_tokens},
                "tools": [
                    {
                        "type": "function",
                        "function": {
                            "name": tool.name,
                            "description": tool.description,
                            "parameters": tool.parameters_schema,
                        },
                    }
                    for tool in request.tools
                ],
            }
            async with self.client.stream("POST", "/api/chat", json=payload) as response:
                response.raise_for_status()
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                        raise ValueError("response too large")
                    body.extend(chunk)
            reply = json.loads(body)
            if reply.get("done") is not True:
                raise ValueError("incomplete response")
            message = reply["message"]
            content = message.get("content", "")
            if not isinstance(content, str):
                raise ValueError("invalid text")
            tools = []
            for tool_call in message.get("tool_calls") or []:
                function = tool_call["function"]
                name, arguments = function["name"], function["arguments"]
                if not isinstance(name, str) or not isinstance(arguments, dict):
                    raise ValueError("invalid tool call")
                tools.append(ModelToolCall(uuid4().hex, name, json.dumps(arguments)))
            usage = ModelUsage(
                input_tokens=max(0, int(reply.get("prompt_eval_count", 0))),
                output_tokens=max(0, int(reply.get("eval_count", 0))),
            )
        except httpx.HTTPError:
            raise ModelUnavailable("ollama_unavailable") from None
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
            raise ModelUnavailable("ollama_invalid_response", retryable=False) from None

        if content:
            yield TextDelta(content)
        truncated = reply.get("done_reason") == "length"
        if not truncated:
            for tool in tools:
                yield ToolCallRequested(tool)
        yield Finished(
            "max_tokens" if truncated else "tool_use" if tools else "end_turn",
            usage,
            model_id=self.model,
        )
