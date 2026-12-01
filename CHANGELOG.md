# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Agent Runtime & Workbench (`ADR 0008`, `ADR 0009`, `ADR 0010`)
- Added agent event protocol (`AgentEventV1`), durable session persistence, SSE streaming, encrypted effect journal, execution policy, approvals, checkpoints, and Docker sandbox adapter.
- Added read, search, edit, `run_command`, `run_tests`, and explorer subagent tools with redaction and workspace conflict handling.
- Added Gemini model adapter, offline/live evaluation harness, hash-chained audit trail, kill switches, rate limits, daily cost caps, and session retention cleanup.

### VS Code Workbench Shell & Parity (`ADR 0011`)
- Adopted `monaco-vscode-api` (Code - OSS 1.145.2) behind a workspace shell preference flag.
- Implemented workspace and read-only snapshot file system providers, Open Folder/Clone, workspace text search, Quick Open, and per-user server-synced settings and keybindings.
- Integrated live agent panel, Agent Sessions, Evidence, Agent Output, Source Control diffs against the starting snapshot, Problems diagnostics, checkpoint Timeline, 16 language grammars, Dark/Light/High Contrast themes, and CodeSPY file icons.
- Added 15 connected Playwright specs (`scripts/vscode_connected_tests.sh`) and storage scrub verification.

### Dev Environment & Session Gateway (`ADR 0014`)
- Added long-lived per-session dev-container sandbox (`AGENT_SANDBOX_MODE=dev_container`) with network disabled, process list/kill routes, and organization kill switch.
- Added authenticated HTTP/WebSocket session gateway for a source-built VS Code server with token isolation, origin/capability checks, and connection auditing.

### Knowledge Graph & Precise SCIP (`ADR 0013`)
- Added deterministic knowledge graph read model, query engine, call resolution (Python, JS/TS, Go, Java, Rust), entrypoints/features, token-budgeted repo map, session-edit overlay, and read-only agent graph tools.
- Added optional `scip-typescript` precise-index lane and linear-time 20k-node scale measurements.

### Security & Usage Accounting
- Added route capability matrix, execution-boundary allowlist check, reviewed security inventory baseline (`scripts/security_inventory.py`), HTTP-only CSRF double-submit hardening, and append-only usage ledger with spend reservations.

### Architecture Reports & Narrative (`ADR 0006`, `ADR 0007`)
- Added evidence-first architecture reports, deterministic graph analytics, architecture rule checks, and report-pinned narrative investigations.
