#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
context=$(mktemp -d "$PWD/work/preview-actions-image.XXXXXX")
trap 'rm -rf -- "$context"' EXIT
cp docker/preview-actions/Dockerfile docker/preview-actions/browser.cjs "$context/"
cp -R frontend/node_modules/playwright-core "$context/playwright-core"
docker build --network=none --pull=false -t codespy-preview-actions:local "$context"
