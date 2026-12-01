#!/usr/bin/env bash
# Runs the connected workbench specs against a fresh local stack: a disposable PostgreSQL, the local API with the scripted
# demo agent (scripts/agent_local.py) and the workbench dev server, then stops what it started.
#   scripts/vscode_connected_tests.sh [playwright args]      needs Docker, uv, node and Chrome
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$(pwd)
ENV_FILE=work/connected.env
LOG=work/connected
mkdir -p work
cleanup() {
  [ -n "${API_PID:-}" ] && kill "$API_PID" 2>/dev/null || true
  [ -n "${VITE_PID:-}" ] && kill "$VITE_PID" 2>/dev/null || true
  docker rm -f codespy-phase2-tests-postgres-1 codespy-phase2-tests-localstack-1 >/dev/null 2>&1 || true
}
trap cleanup EXIT
docker rm -f codespy-phase2-tests-postgres-1 codespy-phase2-tests-localstack-1 >/dev/null 2>&1 || true
rm -f "$ENV_FILE" work/connected-ids.env
uv run --frozen --all-packages --all-groups python scripts/phase2_db.py prepare --env-out "$ENV_FILE" >/dev/null
uv run --frozen --all-packages --all-groups python scripts/agent_local.py --env-file "$ENV_FILE" --ids-out work/connected-ids.env >"$LOG-api.log" 2>&1 &
API_PID=$!
(cd frontend && exec npx vite --config vite.config.vscode.ts --port 5173 >"$ROOT/$LOG-vite.log" 2>&1) &
VITE_PID=$!
for _ in $(seq 1 60); do
  grep -q "Application startup complete" "$LOG-api.log" 2>/dev/null && grep -q "Local:" "$LOG-vite.log" 2>/dev/null && break
  sleep 2
done
# shellcheck disable=SC2046
export $(tr ' ' '\n' < work/connected-ids.env)
export REPOSITORY="$CODESPY_E2E_REPOSITORY" SNAPSHOT="$CODESPY_E2E_SNAPSHOT"
cd frontend
npx playwright test --config playwright.vscode.connected.config.ts "$@"
