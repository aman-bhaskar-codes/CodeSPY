#!/usr/bin/env bash
# Runs the connected workbench specs against a fresh local stack: a disposable PostgreSQL, the local API with the scripted
# demo agent (scripts/agent_local.py) and the workbench dev server, then stops what it started.
#   scripts/vscode_connected_tests.sh [playwright args]      needs Docker, uv, node and Chrome
#   REMOTE=1 scripts/vscode_connected_tests.sh [args]       the dev-environment specs (tests/vscode/remote): also starts a VS Code
#                                                           server in a container (CODESPY_REH_DIR, default work/reh-built-dir;
#                                                           CODESPY_REH_BIN, default code-server-oss) for every session
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$(pwd)
ENV_FILE=work/connected.env
LOG=work/connected
mkdir -p work
cleanup() {
  [ -n "${API_PID:-}" ] && kill "$API_PID" 2>/dev/null || true
  [ -n "${VITE_PID:-}" ] && kill "$VITE_PID" 2>/dev/null || true
  docker rm -f codespy-phase2-tests-postgres-1 codespy-phase2-tests-localstack-1 codespy-remote-test-server >/dev/null 2>&1 || true
}
trap cleanup EXIT
docker rm -f codespy-phase2-tests-postgres-1 codespy-phase2-tests-localstack-1 >/dev/null 2>&1 || true
rm -f "$ENV_FILE" work/connected-ids.env
uv run --frozen --all-packages --all-groups python scripts/phase2_db.py prepare --env-out "$ENV_FILE" >/dev/null
REMOTE_ARGS=()
CONFIG=playwright.vscode.connected.config.ts
if [ "${REMOTE:-}" = "1" ]; then
  REH_DIR=${CODESPY_REH_DIR:-$ROOT/work/reh-built-dir}
  REH_BIN=${CODESPY_REH_BIN:-code-server-oss}
  # the universal dev image when it is built (npm, Go and the rest for task tests), else the slim sandbox image
  if [ -n "${CODESPY_SANDBOX_IMAGE:-}" ]; then DEV_IMAGE=$CODESPY_SANDBOX_IMAGE
  elif docker image inspect codespy-dev-universal:dev >/dev/null 2>&1; then DEV_IMAGE=codespy-dev-universal:dev
  else DEV_IMAGE=codespy-sandbox:dev; fi
  mkdir -p work/remote-ws && chmod 777 work/remote-ws
  printf 'hello from the dev environment\n' > work/remote-ws/README.txt
  openssl rand -hex 16 > work/remote-token
  docker rm -f codespy-remote-test-server >/dev/null 2>&1 || true
  docker run -d --name codespy-remote-test-server -p 127.0.0.1:18000:8000 -e HOME=/tmp/h --tmpfs /tmp:uid=1000 \
    -v "$REH_DIR":/opt/reh:ro -v "$ROOT/work/remote-token":/run/tok:ro -v "$ROOT/work/remote-ws":/workspace \
    --user 1000:1000 "$DEV_IMAGE" "/opt/reh/bin/$REH_BIN" --host 0.0.0.0 --port 8000 \
    --connection-token-file /run/tok --accept-server-license-terms --without-browser-ui >/dev/null
  REMOTE_ARGS=(--remote-server 127.0.0.1:18000 --remote-token-file work/remote-token --preview-container codespy-remote-test-server --preview-port 8010)
  export REMOTE_TOKEN="$(cat work/remote-token)" REMOTE_WORKSPACE="$ROOT/work/remote-ws"
  CONFIG=playwright.vscode.remote.config.ts
fi
uv run --frozen --all-packages --all-groups python scripts/agent_local.py --env-file "$ENV_FILE" --ids-out work/connected-ids.env ${REMOTE_ARGS[@]+"${REMOTE_ARGS[@]}"} >"$LOG-api.log" 2>&1 &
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
npx playwright test --config "$CONFIG" "$@"
