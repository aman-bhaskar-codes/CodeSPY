#!/usr/bin/env bash
# Runs the connected workbench specs against a fresh local stack: a disposable PostgreSQL, the local API with the scripted
# demo agent (scripts/agent_local.py) and the workbench dev server, then stops what it started.
#   scripts/vscode_connected_tests.sh [playwright args]      needs Docker, uv, node and Chrome
#   ESLINT_FIXTURE=1 GALLERY=1 REMOTE=1 ...                mounts existing frontend dependencies read-only for ESLint diagnostics
#   PRODUCTION=1 ...                                       serves the production build (vite build + preview) instead of the dev server
#   GALLERY=1 REMOTE=1 ...                                 also serves the curated extension gallery (reaches open-vsx.org)
#   REMOTE=1 scripts/vscode_connected_tests.sh [args]       the dev-environment specs (tests/vscode/remote): also starts a VS Code
#                                                           server in a container (CODESPY_REH_DIR, default work/reh-built-dir;
#                                                           CODESPY_REH_BIN, default code-server-oss) for every session
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$(pwd)
mkdir -p work
RUN_DIR=$(mktemp -d "$ROOT/work/connected.XXXXXX")
ENV_FILE="$RUN_DIR/owner.env"
LOG="$RUN_DIR/connected"
cleanup() {
  cd "$ROOT" || return
  if [ -n "${VITE_PID:-}" ]; then kill "$VITE_PID" 2>/dev/null || true; fi
  if [ -n "${API_PID:-}" ]; then kill "$API_PID" 2>/dev/null || true; fi
  if [ -n "${VITE_PID:-}" ]; then wait "$VITE_PID" 2>/dev/null || true; fi
  if [ -n "${API_PID:-}" ]; then wait "$API_PID" 2>/dev/null || true; fi
  if [ -n "${REMOTE_ID:-}" ]; then docker rm -f "$REMOTE_ID" >/dev/null || true; fi
  if [ -f "$ENV_FILE" ]; then
    uv run --frozen --all-packages --all-groups python scripts/phase2_db.py cleanup --env-file "$ENV_FILE"
  fi
}
trap cleanup EXIT
uv run --frozen --all-packages --all-groups python scripts/phase2_db.py prepare --connected --env-out "$ENV_FILE" >/dev/null
REMOTE_ARGS=()
CONFIG=playwright.vscode.connected.config.ts
if [ "${REMOTE:-}" = "1" ]; then
  REH_DIR=${CODESPY_REH_DIR:-$ROOT/work/reh-built-dir}
  REH_BIN=${CODESPY_REH_BIN:-code-server-oss}
  # the universal dev image when it is built (npm, Go and the rest for task tests), else the slim sandbox image
  if [ -n "${CODESPY_SANDBOX_IMAGE:-}" ]; then DEV_IMAGE=$CODESPY_SANDBOX_IMAGE
  elif docker image inspect codespy-dev-universal:dev >/dev/null 2>&1; then DEV_IMAGE=codespy-dev-universal:dev
  else DEV_IMAGE=codespy-sandbox:dev; fi
  mkdir -p "$RUN_DIR/remote-ws" && chmod 777 "$RUN_DIR/remote-ws"
  printf 'hello from the dev environment\n' > "$RUN_DIR/remote-ws/README.txt"
  openssl rand -hex 16 > "$RUN_DIR/remote-token"
  REMOTE_CONTAINER="codespy-remote-test-${RUN_DIR##*.}"
  export REMOTE_CONTAINER
  GALLERY_ARGS=()
  SERVER_CMD=("/opt/reh/bin/$REH_BIN" --host 0.0.0.0 --port 8000 --connection-token-file /run/tok --accept-server-license-terms --without-browser-ui)
  if [ "${GALLERY:-}" = "1" ]; then
    # the curated extension gallery: the API serves it (opt-in), the server installs from its keyed address, the workbench from its own origin
    export CODESPY_GALLERY_ENABLED=1 CODESPY_GALLERY_KEY="$(openssl rand -hex 16)"
    export CODESPY_GALLERY_FALLBACK_BASE="http://host.docker.internal:8011/api/v1/extensions/gallery-key/$CODESPY_GALLERY_KEY"
    export CODESPY_GALLERY_DIR="$ROOT/work/gallery-store" VITE_CODESPY_GALLERY=1
    uv run --frozen --all-packages --all-groups python - "$REH_DIR/product.json" "$RUN_DIR/gallery-product.json" "$CODESPY_GALLERY_KEY" <<'PY'
import json, sys
product = json.load(open(sys.argv[1]))
base = f"http://host.docker.internal:8011/api/v1/extensions/gallery-key/{sys.argv[3]}"
product["extensionsGallery"] = {"serviceUrl": base, "itemUrl": base + "/item", "controlUrl": base + "/control",
    "resourceUrlTemplate": base + "/r/{publisher}/{name}/{version}/{path}", "extensionUrlTemplate": base + "/e/{publisher}/{name}/{version}"}
json.dump(product, open(sys.argv[2], "w"))
PY
    GALLERY_ARGS=(--add-host host.docker.internal:host-gateway -v "$RUN_DIR/gallery-product.json":/opt/reh/product.json:ro)
    # Microsoft signs extensions only for its own marketplace: the curated list and the package check replace it
    SERVER_CMD=(sh -c 'mkdir -p /tmp/sd/data/User /tmp/sd/data/Machine && echo "{\"extensions.verifySignature\": false}" | tee /tmp/sd/data/User/settings.json > /tmp/sd/data/Machine/settings.json; exec "$@"' sh "${SERVER_CMD[@]}" --server-data-dir /tmp/sd)
  fi
  if [ "${ESLINT_FIXTURE:-}" = "1" ]; then
    test -f "$ROOT/frontend/node_modules/eslint/package.json"
    mkdir -p "$RUN_DIR/remote-ws/node_modules"
    GALLERY_ARGS+=(-v "$ROOT/frontend/node_modules:/workspace/node_modules:ro")
  fi
  # Match DevContainerSandbox: native extensions can execute from bounded container scratch space.
  REMOTE_ID=$(docker run --pull=never -d --name "$REMOTE_CONTAINER" -p 127.0.0.1:18000:8000 -e HOME=/tmp/h \
    --tmpfs /tmp:rw,nosuid,nodev,exec,size=268435456,mode=1777,uid=1000 \
    -v "$REH_DIR":/opt/reh:ro -v "$RUN_DIR/remote-token":/run/tok:ro -v "$RUN_DIR/remote-ws":/workspace \
    ${GALLERY_ARGS[@]+"${GALLERY_ARGS[@]}"} --user 1000:1000 "$DEV_IMAGE" "${SERVER_CMD[@]}")
  REMOTE_ARGS=(--remote-server 127.0.0.1:18000 --remote-token-file "$RUN_DIR/remote-token" --preview-container "$REMOTE_CONTAINER" --preview-port 8010)
  export REMOTE_TOKEN="$(cat "$RUN_DIR/remote-token")" REMOTE_WORKSPACE="$RUN_DIR/remote-ws"
  CONFIG=playwright.vscode.remote.config.ts
fi
uv run --frozen --all-packages --all-groups python scripts/agent_local.py --env-file "$ENV_FILE" --ids-out "$RUN_DIR/ids.env" ${REMOTE_ARGS[@]+"${REMOTE_ARGS[@]}"} >"$LOG-api.log" 2>&1 &
API_PID=$!
if [ "${PRODUCTION:-}" = "1" ]; then
  (cd frontend && npx vite build --config vite.config.vscode.ts >"$LOG-build.log" 2>&1 && exec npx vite preview --config vite.config.vscode.ts --port 5173 >"$LOG-vite.log" 2>&1) &
else
  (cd frontend && exec npx vite --config vite.config.vscode.ts --port 5173 >"$LOG-vite.log" 2>&1) &
fi
VITE_PID=$!
for _ in $(seq 1 150); do
  grep -q "Application startup complete" "$LOG-api.log" 2>/dev/null && grep -q "Local:" "$LOG-vite.log" 2>/dev/null && break
  sleep 2
done
# shellcheck disable=SC2046
export $(tr ' ' '\n' < "$RUN_DIR/ids.env")
export REPOSITORY="$CODESPY_E2E_REPOSITORY" SNAPSHOT="$CODESPY_E2E_SNAPSHOT"
cd frontend
npx playwright test --config "$CONFIG" --output "$RUN_DIR/playwright" "$@"
