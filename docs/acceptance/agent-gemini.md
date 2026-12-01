# Acceptance: the agent's model over Gemini (local testing)

For trying the agent with a real model using the owner's own Google key. The scripted demo model remains the default.

## What exists

| Part                                                                                              | Where                                              |
| ------------------------------------------------------------------------------------------------- | -------------------------------------------------- |
| `GeminiAgentModel`: the loop's conversation, tools and answers over `streamGenerateContent` (SSE)  | `backend/app/adapters/model/gemini_agent.py`       |
| Local runtime accepts any model; `--model gemini` on the local API script                          | `services/agent/local_runtime.py`, `scripts/agent_local.py` |
| One-call smoke check that prints only model, stop reason, token counts and latency                 | `scripts/gemini_smoke.py`                          |

## How to use it (owner)

```
CODESPY_LIVE_GEMINI=1 GEMINI_API_KEY=<your key> uv run --project backend python scripts/gemini_smoke.py
CODESPY_LIVE_GEMINI=1 GEMINI_API_KEY=<your key> python scripts/agent_local.py --env-file <env> --model gemini
```

Models default to `gemini-3.6-flash` (agent), `gemini-3.5-flash-lite` (fast) and `gemini-3.6-flash` with more thinking (deep); override with `GEMINI_MODEL_AGENT`, `GEMINI_MODEL_FAST`, `GEMINI_MODEL_DEEP`.
The key is read only from the environment. Without `CODESPY_LIVE_GEMINI=1` nothing is sent. With it, the conversation and the demo repository's files go to Google.

## Checks (all offline, against a stand-in server)

1. The request carries the system text, every tool as a function declaration with its full JSON schema, thinking off, and the key only in the `x-goog-api-key` header (`tests/agent/model/test_gemini_agent.py`).
2. Tool results are paired with their calls by name, grouped, and a result with no call is refused before anything is sent.
3. Text arrives as deltas, whole tool calls as calls, usage and an estimated cost at the end; events split across network chunks are reassembled; thought parts are not shown.
4. Finish reasons map to the loop's stop reasons; a blocked prompt is a refusal.
5. 401/403, 429, 5xx, 400, timeouts, connection failures, in-stream errors and oversized events become stable error codes with a retry hint, and never include the key or the provider's body.
6. The loop's real tools (read, patch, run and the rest) all convert (`test_local_runtime.py`).

## Limits

- Not run against the live API by me: that needs the owner's key and is the owner's call (data goes to Google; free-tier keys may use prompts for training, check the terms).
- Thinking is off, so no thought signatures are needed; Gemini 3-class models require them and are not supported yet.
- Cost is an estimate from per-million-token prices (adjustable); the bill is Google's.
- The loop's journal and verifier are unchanged: whatever the model claims is checked the same way as the scripted one.
- Only the local runtime uses this; production wiring and the hosted tier are not part of it.

## Update: first live run (2026-12-01, owner's free-tier key)
- **Defaults were dead:** `gemini-2.5-flash` answers 404 ("no longer available to new users"), so the old defaults failed with `model_request_rejected`. The Pro models answer 429 (no quota on that tier) and several
  flash models (`gemini-3.7-flash`, `gemini-3.8-flash`, `gemini-flash-latest`) answered 503 under demand or timed out. `gemini-3.6-flash` and `gemini-3.5-flash-lite` answered a tool call in 0.7 to 1.5 s. New defaults: agent
  `gemini-3.6-flash`, fast `gemini-3.5-flash-lite`, deep `gemini-3.6-flash` (no Pro on this key) with thinking level `high`; agent and fast use `low`. Live smoke: all three profiles return a tool call.
- **Thought signatures (the cause of the planned build item):** Gemini 3 returns `thoughtSignature` on the function-call part, and a second request that sends the call back **without** it is a 400 ("Function call is missing a
  thought_signature"); with it, 200. The adapter now keeps it as the call's opaque `provider_state`, the loop journals it and returns it unchanged. Checked live in a two-step call; offline tests cover capture, replay, absence
  and the journal round trip.
- **Thinking:** `thinkingLevel` for 3.x and later; budget 0 only for 2.5-class models that allow it (2.5 Pro is left alone).
- Not done: the 11-task evaluation on these models (cost and a cap to be agreed), prompt tuning, a full agent session over Gemini, and the 503-under-demand behaviour (the loop reports the failure; no automatic fallback to another model).
