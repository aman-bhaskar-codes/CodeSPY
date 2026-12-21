# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Building Projects from a Prompt
- Added New Project starters for static sites, small full-stack apps and React. The React stack builds offline from a pinned starter image (`build_react_app`, `AGENT_REACT_STARTER_IMAGE`) and publishes into `public/`; without the image the agent says React cannot be built here.
- Added interactive browser checks against the session preview, run in a disposable container with no network, with linked files (stylesheets, scripts, images, fonts) fetched from the preview into an exact manifest.
- Added an evidence-gated done check: a browser check proves work only if it asserted, held, raised no page error, found no missing linked file and is the latest result. A later edit or shell command revokes earlier proof, and the repair note sent to the model names what the last check lacked.
- Added a take-over mode that runs bounded steps (including the React build) without approvals once the person hands over.
- Fixed a browser-check failure under load: a longer first page load, one retry when a renderer crashes, and the error message now reaches the agent.
- Added repair-before-edit for existing projects (a failing run must be seen first) and review routing to the read-only route.

### Reverse Engineering (`ADR 0017`)
- Added binary and bundle analysis tools: sections, symbols, imports, strings and disassembly for binaries; files, hosts and verification for bundles. Nothing admitted is executed.

### Git, Hosting Runbook & Gallery
- Added Git identity, a token broker and agent Git tools in the workspace, a curated extension gallery, and terminal acceptance coverage.
- Added a single-host demo runbook (documentation only; nothing is deployed).

### Scanner
- Bumped the scanner image's Semgrep from 1.179.0 to 1.190.0, which moves the OpenTelemetry packages past two advisories. The `mcp` and `wcmatch` pins stay exact in every Semgrep release so far, so those advisories remain open until a newer Semgrep ships.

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
