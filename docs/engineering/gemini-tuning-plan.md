# Gemini for the agent: tuning plan (while Bedrock is unavailable)

Decision (owner, 2026-12-01): Gemini does the model work for now, because Bedrock is not working yet. It stays **local and owner-only**:
a hosted deployment still refuses it (`CODESPY_ENVIRONMENT=hosted`), and data sent to Google is the owner's call (`CODESPY_LIVE_GEMINI=1`).
Live calls (free or paid) are the owner's to start; this plan is what can be done offline and what the owner runs.

## What exists
`GeminiAgentModel` (`backend/app/adapters/model/gemini_agent.py`): streaming `generateContent`, every tool as a function declaration, results paired
with calls, thinking off for 2.5-class models, stable error codes. Tested offline against a stand-in server (`tests/agent/model/test_gemini_agent.py`).
Defaults: agent `gemini-2.5-flash`, fast `gemini-2.5-flash-lite`, deep `gemini-2.5-pro` (override with `GEMINI_MODEL_AGENT|FAST|DEEP`).

## Findings that change the plan (from Google's model pages, read 2026-12-01 by a research subagent; not yet confirmed with the owner's key)
- The pages say `gemini-2.5-flash` and `gemini-2.5-pro` are deprecated and, from 2026-12-01, requests to them are routed to other models (to
  `gemini-3.5-flash-lite` and `gemini-3.8-flash` respectively); `gemini-2.5-flash-lite` is still served; 2.5 access is limited to existing users.
  So today's defaults may silently run different models than we tuned for. **Run `scripts/gemini_models.py` first** and set `GEMINI_MODEL_*` to ids it lists.
- The pages name Gemini 3.x (for example `gemini-3.8-flash`, `gemini-3.6-flash`) and Gemini 4 models (`gemini-4-hydrogen`, `gemini-4-carbon`...) with no model labelled
  "recommended for agentic coding". The summary was machine-extracted: treat ids as leads, not facts, until the script confirms them.
- Newer models think by default, and "minimal" thinking is not offered on some. Our adapter sends a thinking budget of 0 only for 2.5-class ids; the
  other models need their level chosen (`thinking_level` in the pages' own API; the `generateContent` field name must be confirmed against the REST reference).
- Gemini 3-class models require thought signatures to be sent back unchanged on function-call turns. The adapter does not do this yet (the loop's
  `ModelMessage` has no field for it). It is the main build item for newer models and needs the live API to verify.

## Plan (in order)
1. **Owner runs** `scripts/gemini_models.py` and `scripts/gemini_smoke.py` for the agent profile; share the output (model ids and counts only).
2. **Offline (can start now):** add a `thought_signature` pass-through to the model message and journal (opaque string per tool call and per final part), replay it exactly,
   test against the stand-in server with signatures present, absent and corrupted; keep behaviour unchanged for models that send none.
3. **Offline:** function-declaration schema hygiene: strip or rewrite JSON Schema keywords the Gemini API rejects (the pages mention `anyOf` and `$ref` limits); a unit test that every real agent tool schema passes the same checks.
4. **Live eval (owner starts, cap proposed first):** run the 11-task harness (`backend/tests/agent/evals`) on each candidate model; record pass rate, tool-call validity,
   steps, tokens, cost. Choose agent/fast/deep ids from the results, not from names.
5. **Prompt tuning:** only after step 4, change the prompt (v3) one thing at a time and re-run the same tasks; keep a change only if pass rate or cost improves.
6. **Guardrails stay:** the loop's journal, verifier, approvals and spend caps do not change; hosted refusal stays until Bedrock or an explicit owner policy decision.
