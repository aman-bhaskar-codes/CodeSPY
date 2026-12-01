# GH-0: Git and GitHub Inventory and ADR 0016

Status: **done** (2026-12-01).

## What was done
- Inventoried current GitHub App auth mode (`backend/app/api/application.py`), archive-only GitHub imports (`backend/app/services/github_acquisition.py`), webhook handling (`backend/app/services/webhooks.py`), and hash-based agent git tools (`backend/app/services/agent/tools/git_tools.py`).
- Confirmed the source-built VS Code server (`work/reh-built-dir/extensions/`) ships `git`, `git-base`, `github`, `github-authentication`, and `merge-conflict`.
- Authored [ADR 0016](../adr/0016-git-and-github-in-dev-environment.md) and the owner GitHub App (`H6`) permission checklist.

## Added after a second pass (2026-12-01, read from the code and run)
- **The server's Git extension runs in the remote extension host.** `frontend/tests/vscode/remote/git.spec.ts` (real container, `REMOTE=1 scripts/vscode_connected_tests.sh`): the workbench lists `Git: Initialize Repository` and running it creates `.git` in the container's workspace, so the built-in `git` extension is active and drives the image's real `git`. (Only that one command was driven; staging, commit, branches, the merge editor and the GitHub extensions were not.)
- **User sign-in:** `GitHubOAuthProvider` (`adapters/github/oauth.py`) uses the App's authorisation flow with PKCE (S256) and a fixed callback; it asks for no `scope` (a GitHub App's permissions come from the App), rejects any grant that does not expire, reads `/user` for the numeric id and keeps the access token **encrypted per person** in `github_user_grants` (`security/oauth.py`, with its expiry). **No refresh token is read or stored**, so a person's grant simply expires and they sign in again (the plan's "refresh tokens stored encrypted" is not built).
- **Installation tokens: no production code mints them.** `GitHubHTTPProvider` (`adapters/github/http.py`) takes `user_token` and `installation_token` callbacks, but they are supplied only by tests: there is no App private key setting, no JWT signing, and no composition root that builds the provider. GH-2's token broker therefore starts from the App private key (an owner secret), JWT signing, and installation-token minting, not from a finished helper.
- **Imports** are archives only (`upload_zip`, `github_archive` through `zipball/<commit>`, `github_public_archive`); access is checked by listing the person's installations and repositories (`/user/installations`), then an installation token fetches the archive.
- **Webhook events accepted** (`services/webhooks.py`): `installation`, `installation_repositories` and `github_app_authorization` (user revoked); a deleted or suspended installation, a repository removed from it, or a revoked user ends the matching bindings. No `push` or pull-request events are handled yet (GH-6 needs `push`).

## Not verified
- Staging, commit, branch, merge-editor and GitHub-extension behaviour inside the running server (`GH-3` / `GH-4`).
- Owner GitHub App permission updates (`H6`).
