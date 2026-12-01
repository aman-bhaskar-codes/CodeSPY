# ADR 0016: Git and GitHub in the Dev Environment

- **Status:** Accepted (GH-0)
- **Date:** 2026-12-01
- **Depends on:** [ADR 0008](0008-agent-runtime-and-execution-policy.md), [ADR 0009](0009-execution-sandbox-tiers.md), [ADR 0011](0011-adopt-vscode-workbench.md), [ADR 0014](0014-dev-environment-vscode-server.md)

## Context

CodeSPY currently imports GitHub repositories as commit archives (`github_archive` and `github_public_archive` in `backend/app/services/github_acquisition.py`), with no `.git` history, branches, or push capability. Its agent `git_status` and `git_diff` tools (`backend/app/services/agent/tools/git_tools.py`) compare workspace files against the admitted snapshot by hash rather than running real Git.

With the adoption of `monaco-vscode-api` (ADR 0011) and the per-session dev-container VS Code server (ADR 0014), developers expect standard VS Code Git and GitHub workflows inside the session workspace while preserving CodeSPY's immutable snapshot evidence model and token-isolation boundaries.

## Inventory (Observed)

1. **Authentication & App Mode:** `backend/app/api/application.py` supports `auth_mode: Literal["disabled", "local_fixture", "github_app"] = "disabled"`.
2. **Import Paths:** `backend/app/contracts/ingestion.py` and `backend/app/services/github_acquisition.py` support `upload_zip`, `github_archive`, and `github_public_archive`.
3. **Webhooks:** `POST /api/v1/webhooks/github` (`backend/app/api/application.py`, `backend/app/services/webhooks.py`) verifies webhook signatures and handles `github_app_authorization`.
4. **Built-in VS Code Server Extensions:** Confirmed present in `work/reh-built-dir/extensions/`:
   - `git`
   - `git-base`
   - `github`
   - `github-authentication`
   - `merge-conflict`

## Decisions

1. **Built-in Git extensions in REH:** Run VS Code's built-in `vscode.git`, `vscode.git-base`, `vscode.github`, and `vscode.merge-conflict` extensions inside the dev-container remote extension host, backed by real `git`.
2. **Real Git working tree, immutable analysis snapshot:** For Git sources, materialize `/workspace` via a partial clone (`git clone --filter=blob:none --no-checkout`) and check out the admitted snapshot commit, verifying tree-digest equality before start. For ZIP uploads, run `git init` with an initial commit. The admitted analysis snapshot remains immutable and separate.
3. **Short-lived credential helper:** Install `git-credential-codespy` in the dev image to request short-lived repository-scoped tokens from the API via the daemon/control channel. Tokens are never written to disk (`store`/`erase` are no-ops) and never placed in container environment variables.
4. **GitHub authentication provider:** Implement CodeSPY's `codespy.core` `github` authentication provider backed by the API token broker so VS Code's standard per-extension consent prompt governs access for `vscode.github` and PR extensions.
5. **Approval policy:** Human-initiated push, publish branch, and PR creation are allowed directly; agent-initiated `git_commit`, `git_branch`, `publish_branch`, and `open_pull_request` require explicit human approval per ADR 0008.
6. **HTTPS over egress proxy:** Git traffic uses HTTPS to allowlisted hosts (`github.com`, `api.github.com`, `codeload.github.com`, `objects.githubusercontent.com`) through the egress proxy; SSH remotes are not supported in v1.
7. **Commit authorship & hooks:** Commits use the person's GitHub identity (`<id>+<login>@users.noreply.github.com` or verified email); `core.hooksPath` defaults to an empty directory unless explicitly enabled per session.

## Owner Checklist (GitHub App Permissions — H6)

Before implementing `GH-1`–`GH-6` against live GitHub repositories, the owner must review and update the GitHub App installation permissions:

- [ ] **Contents:** Read & write (clone private repositories, push branches)
- [ ] **Pull requests:** Read & write (create/update PRs and review comments)
- [ ] **Issues:** Read & write (issues integration in PR extension)
- [ ] **Metadata:** Read (required)
- [ ] **Checks / Commit statuses:** Read (display CI status in PRs)
- [ ] **Workflows:** Read & write *(optional, only if pushing `.github/workflows/` changes)*

## Findings after GH-0 (2026-12-01)

1. The server's built-in Git extension is active in the remote extension host and drives the dev image's real `git` (a `Git: Initialize Repository` run created `.git` in the container; see `docs/acceptance/gh-0-inventory.md`).
2. Decision 3 (short-lived tokens from the API) **depends on code that does not exist**: no App private key setting, JWT signing or installation-token minting, and no stored refresh token. GH-2 must build the minting path first; the App
   private key is an owner-managed secret and the broker must never log or return it.
3. Webhooks today cover installation and user-revocation events only. Re-analysis after a push (GH-6) needs the `push` event added.
