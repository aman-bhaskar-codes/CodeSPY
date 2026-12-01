#!/usr/bin/env bash
# Runs inside the dev image as user `dev`, with no network and a read-only root (the sandbox's own flags): every toolchain starts and
# builds a tiny project offline. Prints one line per check and exits non-zero if any fails.
#   docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
#     --tmpfs /tmp:rw,exec,size=512m --tmpfs /home/dev:rw,exec,size=512m,uid=1000,gid=1000 \
#     -v "$PWD/infra/dev-image/smoke:/smoke:ro" <image> bash /smoke/../smoke.sh
set -uo pipefail
fail=0
check() { # name, command...
  local name=$1; shift
  if out=$("$@" 2>&1); then printf 'ok   %-12s %s\n' "$name" "$(printf '%s' "$out" | head -1)"; else printf 'FAIL %-12s %s\n' "$name" "$(printf '%s' "$out" | head -3 | tr '\n' ' ')"; fail=1; fi
}
S=${SMOKE_DIR:-/smoke}
W=$(mktemp -d)
cp -r "$S"/. "$W"/
check whoami      bash -c '[ "$(id -u)" = 1000 ] && id -un'
check python      python3 "$W/python/hello.py"
check uv          uv --version
check node        node "$W/node/hello.js"
check npm         npm --version
check corepack    corepack --version
check go          bash -c "cd $W/go && go run ."
check java        bash -c "cd $W/java && javac Hello.java && java Hello"
check rust        bash -c "cd $W/rust && cargo build --offline -q && ./target/debug/smoke"
check clippy      bash -c "cd $W/rust && cargo clippy --offline -q"
check rustfmt     bash -c "cd $W/rust && cargo fmt --check"
check c           bash -c "cd $W/c && cmake -S . -B build >/dev/null && cmake --build build >/dev/null && ./build/hello"
check git         bash -c "cd $W && git init -q repo && cd repo && git -c user.name=t -c user.email=t@t commit -q --allow-empty -m x && git log --oneline | wc -l"
check mise        mise --version
check tools       bash -c 'rg --version | head -1 && fd --version && jq --version && sqlite3 --version | cut -d" " -f1 && tmux -V && zsh --version | cut -d" " -f1,2'
check no-network  bash -c '! curl -sS --max-time 3 https://example.com >/dev/null 2>&1 && echo blocked'
check read-only   bash -c '! touch /usr/local/bin/x 2>/dev/null && echo root-is-read-only'
exit $fail
