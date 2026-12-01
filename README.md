<div align="center">

# CodeSPY

**Inspect source. Follow structure. Review evidence.**

A source-code inspection workbench and agentic environment for Python, JavaScript, TypeScript, Go, Java, and Rust repositories.

[Capabilities](#capabilities) · [Architecture](#architecture) · [Quick start](#local-development) · [Documentation](docs/README.md) · [Verification](#verification)

</div>

---

CodeSPY turns a source archive into an immutable snapshot, a file inventory, bounded structural reports, and a deterministic knowledge graph. Scanner results and agent actions are stored with source-linked evidence and human review records.

The central distinction is **what the source establishes, what analysis infers, and what remains unknown**. Implemented, configured, and qualified describe different things.

> **Status (active development):** Core intake, structural analysis, architecture reports, knowledge-graph queries, agent runtime, and the VS Code workbench shell are implemented locally and verified against unit, storage, and local Playwright suites. The dev-container VS Code server (`AGENT_SANDBOX_MODE=dev_container`) is experimental and local/Docker-only. Real Git clone, credential broker, and GitHub integration inside session workspaces are planned. See the [documentation index](docs/README.md) and [changelog](CHANGELOG.md).

## Capabilities

| Area | Implemented behavior | Maturity | Evidence & boundary |
| --- | --- | --- | --- |
| Source intake | ZIP admission, path/expansion checks, immutable snapshots, file hashes, GitHub URL import | Implemented | [Ingestion](docs/acceptance/ingestion.md), [GitHub URL import](docs/acceptance/github-url-import.md) |
| Structural analysis & reports | AST facts, deterministic import/call resolution, graph analytics, architecture rules, narrative | Implemented | [Architecture report](docs/acceptance/architecture-report.md), [AST facts](docs/acceptance/ast-facts.md), [Report narrative](docs/acceptance/report-narrative.md) |
| Knowledge graph | Symbols, calls, entrypoints/features, token-budgeted repo map, session-edit overlay, optional `scip-typescript` lane | Implemented | [ADR 0013](docs/adr/0013-repository-knowledge-graph.md), [Baseline](docs/acceptance/knowledge-graph-baseline.md), [Precise index](docs/acceptance/precise-index.md), [Scale](docs/acceptance/knowledge-graph-scale.md) |
| Security scanning | Isolated Semgrep and Gitleaks adapters; offline npm/uv advisory assessment | Implemented | [Offline scanner](docs/acceptance/offline-scanner.md), [Offline dependencies](docs/acceptance/offline-dependencies.md) |
| Retrieval & memory | Verified source views, secret redaction, chunking, exact/PG FTS/dense retrieval, reviewed memory | Implemented | [Reviewed memory](docs/acceptance/reviewed-memory-context.md), [Dense index](docs/acceptance/dense-index-publication.md) |
| Agent runtime | Durable sessions, SSE stream, encrypted effect journal, policy/approvals, checkpoints, read/edit/exec/graph tools, evaluation harness | Implemented | [ADR 0008](docs/adr/0008-agent-runtime-and-execution-policy.md), [Agent loop](docs/acceptance/agent-loop.md), [Agent runtime](docs/acceptance/agent-runtime.md) |
| VS Code workbench shell | `monaco-vscode-api` (Code - OSS 1.145.2) behind preference flag: workspace/snapshot FS, Open Folder/Clone, search, Quick Open, per-user settings/keybindings, Dark/Light/HC themes, file icons, Source Control, Problems, Timeline, live agent panel | Implemented | [ADR 0011](docs/adr/0011-adopt-vscode-workbench.md), [File systems](docs/acceptance/vscode-file-systems.md), [SCM](docs/acceptance/vscode-scm.md), [Agent panel](docs/acceptance/vscode-agent.md) |
| Dev environment & gateway | One long-lived network-disabled container per session, source-built VS Code server, authenticated HTTP/WS gateway, process list/kill, org kill switch | Experimental (local/Docker) | [ADR 0014](docs/adr/0014-dev-environment-vscode-server.md), [Dev container](docs/acceptance/dev-container.md), [Remote gateway](docs/acceptance/remote-gateway.md) |
| Security hardening & usage | Route capability matrix, execution-boundary allowlist, security inventory baseline, append-only usage ledger and spend reservations | Implemented | [Capabilities](docs/acceptance/capabilities.md), [Execution boundary](docs/acceptance/execution-boundary.md), [Security baseline](docs/acceptance/security-baseline.md), [Usage ledger](docs/acceptance/usage-ledger.md) |
| MCP server | Read-only stdio server (`python -m app.mcp`) exposing 13 scoped tools | Implemented | [MCP integration](docs/acceptance/mcp-integration.md) |
| Git & GitHub in dev workspace | Real shallow clone, credential helper/token broker, built-in Git parity, agent Git tools | Planned | — |

## Architecture

CodeSPY uses a **modular Python backend** (FastAPI + PostgreSQL), a **React / `monaco-vscode-api` frontend**, and **isolated Linux containers** for analysis and agent execution. Storage, queues, scanners, sandboxes, and model providers sit behind typed ports and adapters.

```mermaid
flowchart TB
    Developer[Developer] --> UI[Workbench UI]
    UI -->|Generated API & SSE| API[FastAPI]
    UI -->|HTTP / WebSocket| Gateway[Session Gateway]
    API --> Auth[Session, CSRF & Capability Matrix]
    Auth --> Services[Application Services]

    Services --> DB[(PostgreSQL)]
    Services --> Objects[Object Storage]
    DB --> Outbox[Transactional Outbox]
    Outbox --> Queue[Queue Adapter]
    Queue --> Workers[Leased Workers]
    Workers --> Analysis[Isolated Analysis Containers]
    Services --> Sandbox[Execution Sandbox / Dev Container]
    Gateway --> Sandbox
```

See [architecture notes](docs/architecture/README.md) and the [ADRs](docs/README.md#architecture-decision-records-adrs).

## Local development

### Prerequisites

- **Python 3.12** (`>=3.12,<3.13`) and **uv** (`uv.lock`)
- **Node.js 22** (`>=22.12,<23`, `.nvmrc`) and **npm**
- **Docker with Compose v2** (required for PostgreSQL integration suites, isolated analyzers, and dev-container tests)

### Install dependencies

```bash
git clone https://github.com/aman-bhaskar-codes/CodeSPY.git
cd CodeSPY

uv sync --all-packages --all-groups --frozen
npm ci
npm --prefix tools/typescript-analyzer ci
npm --prefix tools/typescript-analyzer run build
npm --prefix frontend ci
```

*Note: the quick-start commands above were not re-run from a fresh clone in this pass; see [Testing](#testing) for the checks verified locally.*

### Configuration and environment variables

Reference [.env.example](.env.example). Key agent and dev-environment settings:

| Variable | Default | Purpose |
| --- | --- | --- |
| `AGENT_SANDBOX_MODE` | `per_command` | Sandbox mode: `per_command` (ephemeral container per tool call) or `dev_container` (one long-lived container per session, DE-1) |
| `AGENT_VSCODE_SERVER_DIR` | `""` | Local directory containing the source-built VS Code server (`AGENT_SANDBOX_MODE=dev_container` only) |
| `AGENT_VSCODE_SERVER_COMMAND` | `/opt/vscode-server/bin/code-server-oss` | Command executed inside the dev container to start the VS Code server |
| `CODESPY_SANDBOX_IMAGE` | `""` | Built sandbox Docker image tag used by container and connected tests |

Provider credentials remain owner-managed and disabled by default; see [services setup](docs/SERVICES.md), [model runbook](docs/operator-model-runbook.md), and [budget runbook](docs/operator-budget-runbook.md).

## Security model

- Source archives and repositories are untrusted input; analysis tiers never execute uploaded code or install uploaded dependencies.
- Agent execution runs only inside an execution sandbox tier ([ADR 0009](docs/adr/0009-execution-sandbox-tiers.md)) with network disabled, read-only root, dropped capabilities, and human approval for patches and commands ([ADR 0008](docs/adr/0008-agent-runtime-and-execution-policy.md)).
- Every HTTP route declares its required capability in the [capability matrix](docs/acceptance/capabilities.md), checked against the [security baseline](docs/acceptance/security-baseline.md) via `python scripts/security_inventory.py --check`.
- See [SECURITY.md](SECURITY.md) for reporting and operational rules.

## Repository layout

```text
backend/        FastAPI app, services, ports, adapters, Alembic migrations, pytest suites
frontend/       React + monaco-vscode-api workbench, generated API/agent types, Vitest & Playwright specs
tools/          TypeScript analyzer and engineering utilities
infra/          Container definitions and infrastructure configuration
scripts/        Local launchers, DB harnesses, and connected test runners
docs/           ADRs, acceptance records, capability profiles, and operator runbooks
```

## Testing

### Fast static and unit checks (no Docker required)

```bash
uv run --frozen --all-packages --all-groups ruff check backend
uv run --frozen --all-packages --all-groups ruff format --check backend/app backend/tests backend/alembic
uv run --frozen --all-packages --all-groups mypy --config-file backend/pyproject.toml backend/app
uv run --frozen --all-packages --all-groups python scripts/security_inventory.py --check
PYTHONPATH=backend uv run --frozen --all-packages --all-groups pytest backend/tests/agent/remote -q

npm --prefix frontend run typecheck
NODE_OPTIONS=--max-old-space-size=4096 npm --prefix frontend run lint
npm --prefix frontend test -- --run
```

### Connected Playwright specs (requires Docker)

Run the 15 connected browser specs against a local API, PostgreSQL, and built sandbox image:

```bash
bash scripts/vscode_connected_tests.sh
```

See [connected specs record](docs/acceptance/vscode-connected-specs.md) and [database operations](docs/database.md) for PostgreSQL suite instructions (`scripts/phase2_db.py`).

## Verification

- **Frontend:** `tsc --noEmit` and `vitest run` (75 files, 437 tests) pass locally.
- **Backend static & gateway:** `ruff format --check` (1,029 files), `mypy` (436 files), `scripts/security_inventory.py --check`, and `backend/tests/agent/remote` (18 tests) pass locally.
- **Connected browser & container suites:** Recorded in [docs/acceptance/](docs/README.md#acceptance-records); Docker and PostgreSQL suites are gated on local containers and CI services.

## Contributing & roadmap

- Follow [CONTRIBUTING.md](CONTRIBUTING.md): use scoped Conventional Commits (`<type>(<scope>): <imperative description>` under 72 chars), keep changes focused in stacked pull requests, and never rewrite published history.
- Roadmap and milestone history: [CHANGELOG.md](CHANGELOG.md) and [docs/README.md](docs/README.md).

---

[Contributing](CONTRIBUTING.md) · [Security policy](SECURITY.md) · [MIT license](LICENSE)
