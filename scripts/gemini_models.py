"""Owner-run check of which Gemini models your key can use, against the agent's configured defaults.

    CODESPY_LIVE_GEMINI=1 GEMINI_API_KEY=<your key> uv run --project backend python scripts/gemini_models.py

Lists model ids that support ``generateContent`` (a metadata call: no prompt or repository text is sent and it costs nothing),
then says whether each profile's model (agent, fast, deep: the defaults or your ``GEMINI_MODEL_*`` overrides) is among them.
Google retires and re-routes model names, so run this before relying on a default. Prints only model ids and token limits,
never the key. Refuses to run without the opt-in; reads the key only from the environment.
"""

import json
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]
LIST_URL = "https://generativelanguage.googleapis.com/v1beta/models?pageSize=200"


def fetch(key: str) -> list[dict]:
    models: list[dict] = []
    url = LIST_URL
    while url:
        request = urllib.request.Request(url, headers={"x-goog-api-key": key})  # noqa: S310 - fixed https URL
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
            body = json.load(response)
        models += body.get("models", [])
        token = body.get("nextPageToken")
        url = f"{LIST_URL}&pageToken={token}" if token else ""
    return models


def main() -> int:
    from app.adapters.model.gemini_agent import DEFAULT_MODELS

    if os.environ.get("CODESPY_LIVE_GEMINI") != "1":
        print("Refusing: set CODESPY_LIVE_GEMINI=1 to make a live call.")
        return 2
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key:
        print("Refusing: set GEMINI_API_KEY in the environment.")
        return 2
    usable = {
        m["name"].removeprefix("models/"): m
        for m in fetch(key)
        if "generateContent" in m.get("supportedGenerationMethods", [])
    }
    print(f"{len(usable)} models support generateContent for this key:")
    for name, m in sorted(usable.items()):
        print(
            f"  {name}  in={m.get('inputTokenLimit')} out={m.get('outputTokenLimit')}"
        )
    status = 0
    for profile, default in DEFAULT_MODELS.items():
        wanted = os.environ.get(f"GEMINI_MODEL_{profile.upper()}", default)
        found = wanted in usable
        status |= 0 if found else 1
        print(
            f"profile {profile:<5} -> {wanted}: {'available' if found else 'NOT AVAILABLE: set GEMINI_MODEL_' + profile.upper()}"
        )
    return status


if __name__ == "__main__":
    sys.exit(main())
