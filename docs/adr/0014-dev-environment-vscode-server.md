# ADR 0014: Dev environment: one container per session with a VS Code server

Status: **Accepted** by the owner on 2026-11-30 (source build of the server at the library commit; pin-to-1.143 is the fallback)
Date: 2026-11-30
Plan: `.local/plans/dev-environment-terminal-plan.md` (P23), phase DE-0

## Context
The workbench (monaco-vscode-api 40.1.1, Code - OSS 1.145.2) has a spike terminal over our own WebSocket and a
network-less, per-command Docker sandbox (`adapters/sandbox/docker.py`, `docker_terminal.py`). Real terminals, toolchains,
extensions and Git need a long-lived container with a VS Code server (remote extension host, REH) behind a session gateway.

## Findings (DE-0, read-only research; the 1-day REH spike has not been run)
1. **Microsoft's VS Code Server cannot be hosted by us.** Its licence (code.visualstudio.com/license/server, section 5)
   forbids hosting or sharing the software or combining it with an application for others to use, and the docs FAQ answers
   "No" to hosting it as a service. Decision: never ship Microsoft's server binary.
2. **VSCodium REH is MIT but has no build for 1.145.2.** The newest releases are 1.143.17232, 1.143.17183, 1.140.06880
   (assets `vscodium-reh-linux-{x64,arm64}-<tag>.tar.gz`). The workbench library is at 1.145.2, and the server and client
   commits must agree. The licence note covering REH builds specifically was inferred from the repo README, not read.
3. Start flags and `product.json` commit matching are from the plan's earlier reading (openvscode-server notes); the
   primary source (`server.main.ts`) could not be fetched (HTTP 503) and is unverified.

## Decision (proposed)
- Use a **server built from Code - OSS source at the exact commit the library reports** (`c4453f8e…`, version 1.145.2),
  built in CI as a pinned, SHA-256-recorded image layer (needs at least 8 GB RAM to build). The MIT source is the licence basis.
- Fallback if the build is too costly: pin monaco-vscode-api to a version matching VSCodium's 1.143 REH (a frontend
  downgrade; re-run the VSC acceptance specs).
- Keep T1 to T10 of the plan: one container per session, token file, session gateway as the only way in, no port beyond it.

## Consequences
DE-2 includes a source-build pipeline (cost: CI time and a maintained patch-free build). The licence conclusion for any
VSCodium binary stays "inferred" until someone reads its LICENSE and product notes.

## Open items for the owner
- O68: accept source-build vs pin-to-1.143 vs a counsel's reading of the VSCodium terms.
- Permission to download the VSCodium 1.143 REH tarball (size unknown) for the spike, or to clone Code - OSS (large) for the build test.
