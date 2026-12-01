# GH-0: Git and GitHub Inventory and ADR 0016

Status: **done** (2026-12-01).

## What was done
- Inventoried current GitHub App auth mode (`backend/app/api/application.py`), archive-only GitHub imports (`backend/app/services/github_acquisition.py`), webhook handling (`backend/app/services/webhooks.py`), and hash-based agent git tools (`backend/app/services/agent/tools/git_tools.py`).
- Confirmed the source-built VS Code server (`work/reh-built-dir/extensions/`) ships `git`, `git-base`, `github`, `github-authentication`, and `merge-conflict`.
- Authored [ADR 0016](../adr/0016-git-and-github-in-dev-environment.md) and the owner GitHub App (`H6`) permission checklist.

## Not verified
- Live execution of the built-in extensions inside a running remote extension host (`GH-3` / `GH-4`).
- Owner GitHub App permission updates (`H6`).
