#!/usr/bin/env bash
# Build the pinned React starter image. The first build stage runs `npm ci` from the lockfile, so
# this is the one step that needs the network (the npm registry, nothing else); the image it makes
# is run, and checked by scripts/smoke_react_starter.sh, with no network. Base image is not pulled.
set -euo pipefail
cd "$(dirname "$0")/.."
docker build --pull=false -t codespy-react-starter:local infra/starters/react
