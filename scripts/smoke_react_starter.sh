#!/usr/bin/env bash
# Typecheck, test and build the pinned React starter inside its image with no network, then check the
# production output. A copy of the sources goes in a scratch tmpfs; the installed packages are shared
# read-only, so nothing the build writes can reach them. Exit status is the verdict.
set -euo pipefail
image="${1:-codespy-react-starter:local}"
docker run --rm --pull=never --network=none --read-only --cap-drop=ALL \
  --security-opt=no-new-privileges --memory=1g --pids-limit=256 --user=node \
  --tmpfs /work:rw,nosuid,nodev,size=256m,mode=1777 --tmpfs /tmp:rw,nosuid,nodev,size=128m,mode=1777 \
  --env=HOME=/tmp -w /work "$image" bash -ec '
    cp -R /starter/src /starter/index.html /starter/tsconfig.json /starter/vite.config.ts /starter/package.json .
    mkdir node_modules
    for entry in /starter/node_modules/* /starter/node_modules/.bin; do ln -s "$entry" node_modules/; done
    npx --no-install tsc --noEmit
    npx --no-install vitest run
    npx --no-install vite build
    test -s dist/index.html
    ls dist/assets/*.js >/dev/null
    grep -q "assets/" dist/index.html
    ! grep -Eq "https?://[^\"]*\.(js|css)" dist/index.html
    echo "react-starter-smoke: ok"
  '
