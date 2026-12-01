set -euo pipefail
apt-get update -qq && apt-get install -y -qq --no-install-recommends build-essential python3 pkg-config libx11-dev libxkbfile-dev libsecret-1-dev libkrb5-dev git ca-certificates >/dev/null
cd /src
git config --global --add safe.directory /src
git apply --check /patches/reh-no-copilot.patch && git apply /patches/reh-no-copilot.patch
echo "== gulp $(date)"; npm run gulp vscode-reh-linux-arm64-min
echo "== done $(date)"; ls /vscode-reh-linux-arm64 | head
