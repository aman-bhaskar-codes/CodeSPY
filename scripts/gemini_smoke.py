"""Owner-run Gemini smoke check for the agent's model (one tiny call; free-tier keys work).

    CODESPY_LIVE_GEMINI=1 GEMINI_API_KEY=<your key> uv run --project backend \
        python scripts/gemini_smoke.py [--profile agent|fast|deep]

Sends one short prompt that asks for a tool call and prints the model id, the stop reason, token
counts and latency only: never the prompt, the key, or the reply text. Refuses to run without the
opt-in, and reads the key only from the environment.
"""

import argparse
import asyncio
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]


async def run(profile: str) -> int:
    from app.adapters.model.gemini_agent import GeminiAgentModel
    from app.ports.agent_model import (
        Finished,
        ModelMessage,
        ModelRequest,
        ModelToolSpec,
        ModelUnavailable,
        ToolCallRequested,
    )
    from pydantic import SecretStr

    if os.environ.get("CODESPY_LIVE_GEMINI") != "1":
        print("Refusing: set CODESPY_LIVE_GEMINI=1 to make a live call.")
        return 2
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key:
        print("Refusing: set GEMINI_API_KEY in the environment.")
        return 2
    model = GeminiAgentModel(SecretStr(key))
    request = ModelRequest(
        system="You are a test. Use the tool when asked.",
        messages=(ModelMessage("user", "Call the tool echo with text 'ok'."),),
        tools=(
            ModelToolSpec(
                "echo",
                "Echo text back",
                {
                    "type": "object",
                    "properties": {"text": {"type": "string"}},
                    "required": ["text"],
                },
            ),
        ),
        max_tokens=64,
        profile=profile,
    )
    started = time.perf_counter()
    calls = 0
    try:
        async for event in model.stream(request):
            if isinstance(event, ToolCallRequested):
                calls += 1
            if isinstance(event, Finished):
                print(
                    f"gemini ok model={event.model_id} stop={event.stop_reason} "
                    f"tool_calls={calls} in={event.usage.input_tokens} "
                    f"out={event.usage.output_tokens} "
                    f"ms={(time.perf_counter() - started) * 1000:.0f}"
                )
    except ModelUnavailable as error:
        print(f"gemini failed code={error.code} retryable={error.retryable}")
        return 1
    finally:
        await model.aclose()
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=("agent", "fast", "deep"), default="fast")
    sys.exit(asyncio.run(run(parser.parse_args().profile)))


if __name__ == "__main__":
    main()
