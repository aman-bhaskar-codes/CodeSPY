# ruff: noqa: E501
"""The agent's model over Google's Gemini API (``streamGenerateContent``, server-sent events).

This is for local testing with the owner's own key. It implements ``AgentModelPort`` directly: the
conversation goes out as Gemini ``contents``, tools as function declarations, and the answer comes
back as text deltas and whole tool calls. The key is sent only in the ``x-goog-api-key`` header and
is never put in a URL, a log, an error or an event. Nothing here retries: a failed call is reported
and the loop decides. Gemini 3-class models require the ``thoughtSignature`` of a function call to
come back with it on the next request (a missing one is a 400: checked live); the adapter keeps it as
the call's opaque ``provider_state``, which the loop journals and returns unchanged. Thinking is set
per profile (``thinkingLevel`` for 3.x and later, a budget of 0 for 2.5-class models that allow it).
"""

import json
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote
from uuid import uuid4

import httpx
from app.ports.agent_model import (
    Finished,
    ModelEvent,
    ModelMessage,
    ModelRequest,
    ModelToolCall,
    ModelUnavailable,
    ModelUsage,
    StopReason,
    TextDelta,
    ToolCallRequested,
)
from pydantic import SecretStr

GEMINI_HOST = "https://generativelanguage.googleapis.com"
#: Checked live on 2026-12-01 with a free-tier key: gemini-2.5-flash answers 404 "no longer available to new users", the Pro
#: models answer 429 (no quota on that tier) and several flash models answer 503 under demand; these two answered a tool
#: call in about two seconds. "deep" therefore uses the same model as "agent", with more thinking. Run scripts/gemini_models.py
#: and the eval before trusting any default; override with GEMINI_MODEL_AGENT, GEMINI_MODEL_FAST, GEMINI_MODEL_DEEP.
DEFAULT_MODELS: Mapping[str, str] = {
    "agent": "gemini-3.6-flash",
    "fast": "gemini-3.5-flash-lite",
    "deep": "gemini-3.6-flash",
}
#: How much a profile thinks before it acts. Levels are the API's own words; not every model offers every level.
DEFAULT_THINKING: Mapping[str, str] = {"agent": "low", "fast": "low", "deep": "high"}
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
MAX_EVENT_BYTES = 1024 * 1024

_REFUSALS = {"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "IMAGE_SAFETY"}


@dataclass(frozen=True)
class GeminiPrices:
    """US dollars per million tokens. Estimates for the loop's budget; the bill is Google's."""

    input_per_mtok: float = 0.30
    output_per_mtok: float = 2.50

    def micros(self, input_tokens: int, output_tokens: int) -> int:
        return round(input_tokens * self.input_per_mtok + output_tokens * self.output_per_mtok)


def _thinking(model: str, level: str) -> dict[str, Any]:
    """The ``thinkingConfig`` for a model: a level for 3.x and later, no thinking (budget 0) for 2.5-class models."""
    if model.startswith("gemini-2.5"):
        return {} if "pro" in model else {"thinkingBudget": 0}  # 2.5 Pro cannot switch thinking off
    return {"thinkingLevel": level}


def _contents(messages: tuple[ModelMessage, ...]) -> list[dict[str, Any]]:
    """The conversation as Gemini contents: tool results grouped, roles merged where they repeat."""
    names: dict[str, str] = {}
    contents: list[dict[str, Any]] = []

    def add(role: str, parts: list[dict[str, Any]]) -> None:
        if not parts:
            return
        if contents and contents[-1]["role"] == role:
            contents[-1]["parts"].extend(parts)
        else:
            contents.append({"role": role, "parts": parts})

    for message in messages:
        if message.role == "tool":
            name = names.get(message.tool_call_id or "")
            if name is None:
                raise ValueError("a tool result has no call before it")
            add(
                "user",
                [{"functionResponse": {"name": name, "response": {"result": message.text}}}],
            )
        elif message.role == "assistant":
            parts: list[dict[str, Any]] = []
            if message.text:
                parts.append({"text": message.text})
            for call in message.tool_calls:
                names[call.id] = call.name
                part: dict[str, Any] = {
                    "functionCall": {"name": call.name, "args": json.loads(call.arguments_json)}
                }
                if call.provider_state:
                    part["thoughtSignature"] = call.provider_state  # returned exactly as it came
                parts.append(part)
            add("model", parts)
        else:
            add("user", [{"text": message.text}] if message.text else [])
    return contents


def build_body(
    request: ModelRequest, model: str = "", thinking: Mapping[str, str] = DEFAULT_THINKING
) -> dict[str, Any]:
    config: dict[str, Any] = {"maxOutputTokens": request.max_tokens}
    thinking_config = _thinking(model, thinking.get(request.profile, "low")) if model else {}
    if thinking_config:
        config["thinkingConfig"] = thinking_config
    body: dict[str, Any] = {"contents": _contents(request.messages), "generationConfig": config}
    if request.system:
        body["systemInstruction"] = {"parts": [{"text": request.system}]}
    if request.tools:
        body["tools"] = [
            {
                "functionDeclarations": [
                    {
                        "name": tool.name,
                        "description": tool.description,
                        "parametersJsonSchema": tool.parameters_schema,
                    }
                    for tool in request.tools
                ]
            }
        ]
    return body


class GeminiAgentModel:
    def __init__(
        self,
        api_key: SecretStr,
        *,
        models: Mapping[str, str] | None = None,
        thinking: Mapping[str, str] | None = None,
        prices: GeminiPrices | None = None,
        client: httpx.AsyncClient | None = None,
        base_url: str = GEMINI_HOST,
        timeout_s: float = 120.0,
    ) -> None:
        if not api_key.get_secret_value():
            raise ValueError("a Gemini API key is required")
        self._key = api_key
        self._models = {**DEFAULT_MODELS, **(models or {})}
        self._thinking = {**DEFAULT_THINKING, **(thinking or {})}
        self._prices = prices or GeminiPrices()
        self._base = base_url.rstrip("/")
        self._client = client
        self._owns_client = client is None
        self._timeout = httpx.Timeout(timeout_s, connect=10.0)

    def stream(self, request: ModelRequest) -> AsyncIterator[ModelEvent]:
        return self._stream(request)

    async def aclose(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                transport=httpx.AsyncHTTPTransport(retries=0),
                follow_redirects=False,
                trust_env=False,  # no proxy or netrc: the key goes to Google only
            )
        return self._client

    async def _stream(self, request: ModelRequest) -> AsyncIterator[ModelEvent]:
        model = self._models.get(request.profile, self._models["agent"])
        try:
            body = build_body(request, model, self._thinking)
        except (ValueError, TypeError):
            raise ModelUnavailable("model_request_invalid", retryable=False) from None
        url = f"{self._base}/v1beta/models/{quote(model, safe='')}:streamGenerateContent?alt=sse"
        headers = {
            "x-goog-api-key": self._key.get_secret_value(),
            "content-type": "application/json",
        }
        calls = 0
        finish: str | None = None
        usage: dict[str, Any] = {}
        blocked = False
        received = 0
        try:
            async with self._http().stream(
                "POST",
                url,
                headers=headers,
                content=json.dumps(body).encode(),
                timeout=self._timeout,
            ) as response:
                if response.status_code >= 300:
                    raise self._failure(response.status_code)
                buffer = ""
                async for chunk in response.aiter_text():
                    received += len(chunk)
                    if received > MAX_RESPONSE_BYTES:
                        raise ModelUnavailable("model_response_too_large", retryable=False)
                    buffer += chunk
                    if len(buffer) > MAX_EVENT_BYTES:
                        raise ModelUnavailable("model_response_too_large", retryable=False)
                    while (end := _event_end(buffer)) is not None:
                        raw, buffer = buffer[: end[0]], buffer[end[1] :]
                        data = _data(raw)
                        if data is None:
                            continue
                        if "error" in data:
                            raise ModelUnavailable("model_error", retryable=False)
                        if data.get("usageMetadata"):
                            usage = data["usageMetadata"]
                        if data.get("promptFeedback", {}).get("blockReason"):
                            blocked = True
                        for candidate in data.get("candidates", []):
                            for part in candidate.get("content", {}).get("parts", []):
                                if part.get("thought"):
                                    continue
                                if isinstance(part.get("text"), str) and part["text"]:
                                    yield TextDelta(part["text"])
                                elif "functionCall" in part:
                                    call = part["functionCall"]
                                    calls += 1
                                    yield ToolCallRequested(
                                        ModelToolCall(
                                            id="g" + uuid4().hex[:16],
                                            name=str(call.get("name", "")),
                                            arguments_json=json.dumps(call.get("args") or {}),
                                            provider_state=part.get("thoughtSignature") or None,
                                        )
                                    )
                            finish = candidate.get("finishReason") or finish
        except ModelUnavailable:
            raise
        except httpx.TimeoutException:
            raise ModelUnavailable("model_timeout", retryable=True) from None
        except httpx.HTTPError:
            raise ModelUnavailable("model_unreachable", retryable=True) from None
        yield Finished(
            _stop_reason(finish, calls, blocked),
            self._usage(usage),
            model_id=model,
        )

    def _usage(self, raw: Mapping[str, Any]) -> ModelUsage:
        prompt = int(raw.get("promptTokenCount") or 0)
        cached = int(raw.get("cachedContentTokenCount") or 0)
        out = int(raw.get("candidatesTokenCount") or 0) + int(raw.get("thoughtsTokenCount") or 0)
        return ModelUsage(
            input_tokens=prompt,
            output_tokens=out,
            cache_read_tokens=cached,
            cost_micros=self._prices.micros(prompt, out),
        )

    @staticmethod
    def _failure(status: int) -> ModelUnavailable:
        if status in (401, 403):
            return ModelUnavailable("model_authentication", retryable=False)
        if status == 429:
            return ModelUnavailable("model_rate_limited", retryable=True)
        if status >= 500:
            return ModelUnavailable("model_unavailable", retryable=True)
        return ModelUnavailable("model_request_rejected", retryable=False)


def _event_end(buffer: str) -> tuple[int, int] | None:
    """Where the first complete SSE event in the buffer stops and where the next starts."""
    best: tuple[int, int] | None = None
    for separator in ("\r\n\r\n", "\n\n", "\r\r"):
        at = buffer.find(separator)
        if at >= 0 and (best is None or at < best[0]):
            best = (at, at + len(separator))
    return best


def _data(event: str) -> dict[str, Any] | None:
    lines = [line[5:].lstrip() for line in event.splitlines() if line.startswith("data:")]
    if not lines:
        return None
    try:
        value = json.loads("\n".join(lines))
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _stop_reason(finish: str | None, calls: int, blocked: bool) -> StopReason:
    if blocked or finish in _REFUSALS:
        return "refusal"
    if finish == "MAX_TOKENS":
        return "max_tokens"
    if finish in (None, "STOP", "FINISH_REASON_UNSPECIFIED"):
        return "tool_use" if calls else "end_turn"
    return "tool_use" if calls and finish == "STOP" else "error"
