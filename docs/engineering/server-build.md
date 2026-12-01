# VS Code server (REH) built from source (DE-2)

Result (2026-12-01): a Linux **arm64** server built from Code - OSS at commit `c4453f8ea430795f941c1b2ff6c9321135a74a02`
(version 1.145.2, the commit the workbench library `@codingame/monaco-vscode-*` 40.1.1 reports), without the Copilot built-in extension.

| Item | Value |
|---|---|
| Tarball | `work/reh-built/codespy-reh-1.145.2-linux-arm64.tar.gz` (git-ignored) |
| Size | 161,541,255 bytes (443 MB unpacked) |
| SHA-256 | `61821fc6ae23da4784fba7167e03ded8b9f46668cae9131d8d7732d9c6302423` |
| Binary | `bin/code-server-oss` |
| `product.json` | version 1.145.2, commit `c4453f8e...` (set by the build; no `quality` field) |
| Node (build) | 24.22.1 from the official `node:24.22.1-trixie` image, digest `sha256:f1e034976f948cf212ef1f659c12e5dd58ac7eab947831813e81a62401ca38be` (Debian 13, gcc 14), arm64 |
| Docker memory | 8 GB (the repository's gulp script sets a heap of 8 GB) |
| Time | `npm ci` about 11 minutes; compile and package about 8 minutes on 8 CPUs |

## How to reproduce
1. Fetch the source at the commit: `git init; git remote add origin https://github.com/microsoft/vscode.git; git fetch --depth 1 origin c4453f8e...; git checkout FETCH_HEAD` into a throwaway folder (here `work/vscode-src`).
2. First run only: install the dependencies in the build container (`npm ci`, 11 minutes) into a named volume mounted at `/src/node_modules`.
3. Run `infra/dev-image/build-reh.sh` in a `node:24.22.1-trixie` container with the checkout at `/src`, the volume, and `infra/dev-image/patches` at `/patches` (read-only). It applies `patches/reh-no-copilot.patch` and runs `npm run gulp vscode-reh-linux-arm64-min`.
4. Copy the result out of the container (`docker cp <container>:/vscode-reh-linux-arm64/. <dir>`), then tar it. The output folder must **not** be a bind mount (the build deletes it; a mount gives EBUSY).

## Deviations and lessons
- **Debian 12 (bookworm, gcc 12) cannot compile** the native modules against Electron's headers; Debian 13 (gcc 14) can.
- **One build-script patch** (`infra/dev-image/patches/reh-no-copilot.patch`): the REH build tries to prepare the built-in Copilot extension
  and failed (`Copilot SDK directory not found`). The patch removes the Copilot compile and shim tasks from `build/gulpfile.reh.ts`. We do not
  ship Copilot; the output has no `extensions/copilot`. No product source was changed.
- x64 was not built (this host is arm64). The hosted tier will need an x64 build: same steps on an x64 builder (the plan's CI).
- The build was run by hand, not in CI; no SBOM or vulnerability scan was made.

## Verified with this build
- Runs as a non-root user (uid 1000) with its directory mounted read-only; without the token the root path answers 403; `/version` returns the commit.
- The workbench (library 1.145.2) connected through the session gateway **without** any commit override: the Explorer listed the remote folder,
  the terminal opened, and a fresh browser tab showed **no console errors** (the version-skew errors seen with the 1.143 server are gone).
- `AGENT_VSCODE_SERVER_COMMAND` defaults to `/opt/vscode-server/bin/code-server-oss`, which is this build's binary.
- Started through `DevContainerSandbox.remote_target` inside a no-network dev container and reached through the gateway (version and file read,
  no token in the response): opt-in test `backend/tests/agent/sandbox/test_dev_server.py` with `CODESPY_REH_DIR=<built dir>` and
  `CODESPY_REH_BIN=code-server-oss` passes. The URL prefix for this build is `oss-<commit>` (no `quality` in its `product.json`).
- Not verified: a mismatched-commit connection, crash restart, the build inside the dev image.
