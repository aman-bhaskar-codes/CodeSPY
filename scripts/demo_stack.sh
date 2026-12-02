#!/usr/bin/env bash
# Starts the local demo stack and leaves it running: disposable PostgreSQL, the local API with the agent on Gemini (owner's own key
# from .env: only GEMINI_* variables are read) and the workbench at http://127.0.0.1:5173/vscode.html?... (URL is printed).
# Stop it with Ctrl+C. Gemini sends the conversation and the demo repository's files to Google.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$(pwd)
ENV_FILE=work/connected.env
mkdir -p work
for v in GEMINI_API_KEY; do
  val=$(grep -E "^$v=" .env | head -1 | cut -d= -f2- | tr -d "\"'")
  export "$v=$val"
done
export CODESPY_LIVE_GEMINI=1
# the 3.6 flash agent profile is flaky on the free tier (model_unavailable); the lite model answers reliably for the demo
export GEMINI_MODEL_AGENT=${GEMINI_MODEL_AGENT:-gemini-3.5-flash-lite}
cleanup() {
  [ -n "${API_PID:-}" ] && kill "$API_PID" 2>/dev/null || true
  [ -n "${VITE_PID:-}" ] && kill "$VITE_PID" 2>/dev/null || true
  docker rm -f codespy-phase2-tests-postgres-1 codespy-phase2-tests-localstack-1 >/dev/null 2>&1 || true
}
trap cleanup EXIT
docker rm -f codespy-phase2-tests-postgres-1 codespy-phase2-tests-localstack-1 >/dev/null 2>&1 || true
rm -f "$ENV_FILE" work/connected-ids.env
uv run --frozen --all-packages --all-groups python scripts/phase2_db.py prepare --env-out "$ENV_FILE" >/dev/null
uv run --frozen --all-packages --all-groups python scripts/agent_local.py --env-file "$ENV_FILE" --ids-out work/connected-ids.env --model gemini >work/demo-api.log 2>&1 &
API_PID=$!
(cd frontend && exec npx vite --config vite.config.vscode.ts --port 5173 >"$ROOT/work/demo-vite.log" 2>&1) &
VITE_PID=$!
for _ in $(seq 1 60); do
  grep -q "Application startup complete" work/demo-api.log 2>/dev/null && grep -q "Local:" work/demo-vite.log 2>/dev/null && break
  sleep 2
done
export $(tr ' ' '\n' < work/connected-ids.env)
echo "READY http://127.0.0.1:5173/vscode.html?repo=$CODESPY_E2E_REPOSITORY&snapshot=$CODESPY_E2E_SNAPSHOT"
wait
