# DE-4: the universal dev image (first slice)

Status: **partial** (2026-12-01). Files: `infra/dev-image/{Dockerfile,pins.toml,update_pins.py,base.digest,smoke.sh,smoke/}`, `scripts/build_dev_image.py`.

## Built and checked (arm64, this machine)
`python scripts/build_dev_image.py` built `codespy-dev-universal:dev` (3.57 GB on disk) and ran the smoke checks under the sandbox's own flags (no network,
read-only root, no capabilities, `no-new-privileges`, tmpfs home): all 17 checks pass.

| Item | Version in the image |
|---|---|
| Base | Ubuntu 24.04, pinned by digest `sha256:562111b8...29e6b` (`base.digest`) |
| Python / uv / pipx | 3.12.3 (distribution) / 0.13.10 / distribution |
| Node / corepack / npm | 22.23.5 / 0.36.0 / 10.9.9 |
| Go | 1.27.4 |
| Java | OpenJDK 21.0.13.1 (Temurin) |
| Rust | rustc and cargo 1.100.1 (minimal profile, clippy, rustfmt) |
| C and C++ | gcc 13.3.0, clang 18.1.3, cmake 3.28.3, gdb |
| mise | 2026.11.16 |
| Tools | git 2.43.0 with git-lfs, ripgrep 14.1.0, fd, jq, sqlite3, tmux, zsh, vim, nano, unzip, zip, openssh-client, less |

Smoke checks: user is `dev` (uid 1000); Python, uv, Node, npm, corepack, Go, Java, Rust (`cargo build --offline`, clippy, rustfmt), C (cmake), git commit, mise,
the tool set; the network is blocked and the root file system is read-only. Fixtures are in `infra/dev-image/smoke/`.

Pinning: each toolchain archive is downloaded, then unpacked only if its SHA-256 equals `pins.toml` (published by the vendor, fetched by `update_pins.py`, which reads
only checksum files). A first build failed on `corepack enable` (Node was not on PATH yet inside that step); fixed.

## Not done (differs from the plan's DE-4)
- Only arm64 was built; the x86_64 pins exist but no x86_64 image was built or smoke-tested.
- Rust is not hash-pinned (`rustup` fetches `stable` and verifies its own manifests; the version above is what was installed). Ubuntu packages come from apt, unpinned; no SBOM (syft) and no vulnerability scan (grype).
- No Maven or Gradle (to be added through `mise` on demand), no Python version managers beyond `uv`, and `mise install` from `.tool-versions` and its in-terminal prompt (needs the network modes of DE-5) are not built.
- The VS Code server is not in the image (mounted at run time); the sandbox adapter still uses `codespy-sandbox:dev` until `AGENT_SANDBOX_IMAGE` is pointed at this image; the dev container with this image was not run end to end.
- Size: 3.57 GB uncompressed on disk; the compressed size for a registry and the Fargate (SOCI) question were not measured. Per-language "slim" images are not built.

## Update: the dev container on this image (2026-12-01)
- With `CODESPY_SANDBOX_IMAGE=codespy-dev-universal:dev` the whole sandbox suite (163 tests: the shared contract, the Docker and dev-container isolation and terminal tests, the
  dev-container specifics, the server in the container through the gateway) passes, and the 4 remote Playwright specs pass with the source-built server running in this image. The same
  dev-container tests also pass on the old slim image (the toolchain test skips there).
- A new test runs Node, Go, Java, Rust and Python in the dev container under its real flags (no network, read-only root, no capabilities).
- **Finding and fix:** `go run` failed with "permission denied" because the container's scratch space (`/tmp` and the home tmpfs) was mounted `noexec` and Go builds into `/tmp`
  and runs the result. Docker's tmpfs default is also noexec, so the fix sets `exec` explicitly for the dev container only (still `nosuid`, bounded size, no network, read-only root,
  no capabilities; the workspace bind mount could already execute files). The per-command Docker sandbox keeps `noexec`.
- Not done: the sandbox image used by the product (`AGENT_SANDBOX_IMAGE`) is still chosen by the operator; no default switch; no end-to-end agent session on a dev container; Python and npm package
  installs (need network modes, DE-5) and `mise install` were not tried.
