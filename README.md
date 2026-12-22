<div align="center">

# CodeSPY

**Give it a prompt. An AI engineer builds, runs, checks and repairs the project, in a browser IDE you can take over at any time.**

Reverse engineering of source, bundles and binaries is the core skill. Every claim is tied to evidence you can open.

**[▶ Watch the version 1 tour (3 minutes)](https://github.com/aman-bhaskar-codes/CodeSPY/releases/download/v1.0.0/CodeSPY-v1-tour.mp4)**: agent scenes are a scripted-model replay, labelled on screen.

[What it does](#what-it-does) · [Status](#status-read-this-first) · [Architecture](#architecture) · [Run it](#run-it-locally) · [Testing](#testing) · [Security](#security-model) · [Documentation](docs/README.md)

</div>

---

## What it does

CodeSPY is a VS Code style workbench (Code - OSS through `monaco-vscode-api`) with an agent beside the editor. It does two jobs with the same evidence discipline.

**1. Build a project from a prompt.** Start a New Project, describe what you want, and the agent writes the files, starts a preview, drives the page in a real browser, reads what happened, and repairs what it got wrong before it says it is done.

- **Stacks:** static sites, small full-stack apps (server plus page), and React (built offline from a pinned starter, then served from `public/`).
- **Proof before "done":** a browser check counts only if it asserted something, the assertion held, the page raised no error, no linked file was missing, and it is the latest check. A later edit or shell command revokes earlier proof. When the model stops without proof, the done gate sends it a specific note about what the last check lacked.
- **You stay in control:** Ask, Plan and Act modes; approvals for patches and commands; checkpoints and a timeline; and a take-over mode that runs the safe, bounded steps unattended once you hand over.

**2. Reverse engineer anything.** Source archives, JavaScript bundles, and binaries are admitted as immutable, hashed snapshots and analysed without ever being run.

- **Source:** AST facts, call and import resolution, a deterministic knowledge graph, an architecture report, and a token-budgeted repository map.
- **Bundles and binaries:** bundle files, hosts and verification; binary sections, symbols, imports, strings and disassembly ([ADR 0017](docs/adr/0017-reverse-engineering-binaries.md)).
- **Findings:** isolated Semgrep and Gitleaks runs plus an offline dependency advisory check, stored with source-linked evidence and human review records.

The central distinction is **what the source establishes, what analysis infers, and what remains unknown**. *Implemented*, *configured* and *qualified* mean different things here, and this README keeps them apart.

## Status: read this first

> **The IDE is not qualified.** The agent's building and verification paths are implemented and tested, but the final paired live evaluation against real models has not been run, and the built-in workflow guides are not complete. The [agent versatility record](docs/acceptance/agent-versatility-v2.md) lists the evidence level of every capability.

What has actually been seen working with a real model (Gemini, synthetic projects only):

| Proof | Result |
| --- | --- |
| Prompt to a working full-stack task tracker, with a seeded bug found and repaired by the agent | Passed live |
| Prompt to a React counter app, built offline and verified in the browser | Passed live, twice |
| Notes app (fresh page, blank submit stores nothing, search follow-up) | 3 of 4 independent checks; the search follow-up stopped when the free quota ran out |
| The larger main model completing a notes app | Never completed (quota and server errors) |

Everything else is verified with scripted models, unit and journey tests, real containers, and connected browser specs.

Hosting comes last, after development, testing and proof of work. Nothing here has been deployed: the Terraform under `infra/terraform` has not been applied, and no code or test makes an AWS call.

## Capabilities

| Area | What exists | Maturity | Evidence |
| --- | --- | --- | --- |
| New Project and agent building | Static, full-stack and React starters; browser actions against the session preview; evidence-gated done check; Ask / Plan / Act and take-over | Implemented; live-proven on two apps | [New Project](docs/acceptance/new-project.md), [Browser actions](docs/acceptance/browser-actions.md), [Agent versatility](docs/acceptance/agent-versatility-v2.md) |
| Agent runtime | Durable sessions, SSE stream, encrypted effect journal, policy and approvals, checkpoints, read / edit / exec / graph tools, evaluation harness | Implemented | [ADR 0008](docs/adr/0008-agent-runtime-and-execution-policy.md), [Agent loop](docs/acceptance/agent-loop.md), [Agent runtime](docs/acceptance/agent-runtime.md) |
| Source intake | ZIP admission, path and expansion checks, immutable snapshots, file hashes, GitHub URL import | Implemented | [Ingestion](docs/acceptance/ingestion.md), [GitHub URL import](docs/acceptance/github-url-import.md) |
| Structure and reports | AST facts, import and call resolution, graph analytics, architecture rules, narrative | Implemented | [Architecture report](docs/acceptance/architecture-report.md), [AST facts](docs/acceptance/ast-facts.md) |
| Knowledge graph | Symbols, calls, features, repository map, session-edit overlay, optional `scip-typescript` lane | Implemented | [ADR 0013](docs/adr/0013-repository-knowledge-graph.md), [Baseline](docs/acceptance/knowledge-graph-baseline.md) |
| Binary and bundle analysis | Sections, symbols, imports, strings, disassembly; bundle files, hosts and verification | Implemented | [Binary analysis](docs/acceptance/binary-analysis.md) |
| Security scanning | Semgrep and Gitleaks in an offline, pinned scanner image; offline npm and uv advisory assessment | Implemented | [Offline scanner](docs/acceptance/offline-scanner.md), [Offline dependencies](docs/acceptance/offline-dependencies.md) |
| Retrieval and memory | Verified source views, secret redaction, exact, full-text and dense retrieval, reviewed memory | Implemented | [Reviewed memory](docs/acceptance/reviewed-memory-context.md), [Dense index](docs/acceptance/dense-index-publication.md) |
| Workbench | Workspace and snapshot file systems, search, Quick Open, settings, themes, Source Control, Problems, Timeline, terminal, live agent panel, curated extension gallery | Implemented | [ADR 0011](docs/adr/0011-adopt-vscode-workbench.md), [Agent panel](docs/acceptance/vscode-agent.md), [Extension gallery](docs/acceptance/extension-gallery.md) |
| Git in the workspace | Git identity, token broker, built-in Git parity, agent Git tools | Implemented locally | [Git workspace](docs/acceptance/git-workspace.md), [Token broker](docs/acceptance/git-token-broker.md), [Git extension](docs/acceptance/git-extension.md) |
| Dev environment and gateway | One long-lived network-disabled container per session, source-built VS Code server, authenticated HTTP and WebSocket gateway, org kill switch | Experimental (local Docker) | [ADR 0014](docs/adr/0014-dev-environment-vscode-server.md), [Dev container](docs/acceptance/dev-container.md), [Remote gateway](docs/acceptance/remote-gateway.md) |
| Security hardening and usage | Route capability matrix, execution-boundary allowlist, reviewed security inventory, append-only usage ledger, spend reservations | Implemented | [Capabilities](docs/acceptance/capabilities.md), [Security baseline](docs/acceptance/security-baseline.md), [Usage ledger](docs/acceptance/usage-ledger.md) |
| MCP server | Read-only stdio server (`python -m app.mcp`) exposing 13 scoped tools | Implemented | [MCP integration](docs/acceptance/mcp-integration.md) |
| Single-host demo hosting | Runbook for one machine (Postgres, host process, Caddy); invite-only GitHub App sign-in | Documented, not deployed | [Runbook](docs/operator-single-host-runbook.md), [Production entrypoint](docs/acceptance/production-entrypoint.md) |

## Architecture

A modular Python backend (FastAPI and PostgreSQL), a React and `monaco-vscode-api` frontend, and isolated Linux containers for analysis and for everything the agent runs. Storage, queues, scanners, sandboxes, browsers and model providers sit behind typed ports and adapters. **Uploaded code runs only in an authorised sandbox, never in the API, the worker, the analyzer or the scanner.**

```mermaid
flowchart TB
    Developer[Developer] --> UI[Workbench UI]
    UI -->|Generated API and SSE| API[FastAPI]
    UI -->|HTTP / WebSocket| Gateway[Session Gateway]
    API --> Auth[Session, CSRF and Capability Matrix]
    Auth --> Services[Application Services]

    Services --> DB[(PostgreSQL)]
    Services --> Objects[Object Storage]
    DB --> Outbox[Transactional Outbox]
    Outbox --> Queue[Queue Adapter]
    Queue --> Workers[Leased Workers]
    Workers --> Analysis[Isolated Analysis and Scanner Containers]

    Services --> Agent[Agent Runtime]
    Agent -->|policy and approval| Sandbox[Execution Sandbox / Dev Container]
    Agent --> Preview[Session Preview]
    Agent --> Browser[Disposable Browser Container]
    Browser -->|HTML copied in, no network| Preview
    Agent --> Model[Model Provider Port]
    Gateway --> Sandbox
```

Read more in the [architecture notes](docs/architecture/README.md) and the [ADRs](docs/README.md#architecture-decision-records-adrs).

## Run it locally

### Prerequisites

- **Python 3.12** (`>=3.12,<3.13`) and **uv**
- **Node.js 22** (`>=22.12,<23`, see `.nvmrc`) and **npm**
- **Docker with Compose v2**, needed for PostgreSQL suites, isolated analyzers, sandboxes, the preview browser and the connected specs

### Install

```bash
git clone https://github.com/aman-bhaskar-codes/CodeSPY.git
cd CodeSPY

uv sync --all-packages --all-groups --frozen
npm ci
npm --prefix tools/typescript-analyzer ci
npm --prefix tools/typescript-analyzer run build
npm --prefix frontend ci
```

### Try the agent without a model key

A scripted local agent over a demo workspace needs only PostgreSQL:

```bash
uv run --frozen --all-packages --all-groups python scripts/agent_local.py --env-file <owned env file>
npm --prefix frontend run dev
```

`scripts/agent_local.py` prints the repository and snapshot ids the browser test uses and serves the API on `127.0.0.1:8000`; the frontend proxies `/api` to it. The full replayed end-to-end demo (New Project, build, preview, browser check, repair) is `scripts/demo_browser_repair.py --replay`; its header lists the Docker images and the built workbench server it needs.

### Use a live model (optional, owner-managed)

Provider credentials are never generated and stay disabled by default. To run the live demo you supply your own Gemini key. Content goes to Google, so use synthetic projects only. Keep the key in a git-ignored file and only source it into the process that needs it.

```bash
CODESPY_LIVE_GEMINI=1 GEMINI_API_KEY=... uv run --frozen --all-packages --all-groups \
  python scripts/demo_browser_repair.py --live --website
```

### Configuration

See [.env.example](.env.example) for the base settings. The agent and its sandboxes read these:

| Variable | Default | Purpose |
| --- | --- | --- |
| `AGENT_SANDBOX_MODE` | `per_command` | `per_command` runs each tool call in an ephemeral container; `dev_container` keeps one long-lived container per session |
| `AGENT_VSCODE_SERVER_DIR` | `""` | Directory holding the source-built VS Code server (`dev_container` mode only) |
| `AGENT_BROWSER_ACTIONS_IMAGE` | unset | Image the agent's browser checks run in (`codespy-preview-actions:local`, built by `scripts/build_preview_actions_image.sh`) |
| `AGENT_REACT_STARTER_IMAGE` | unset | Offline React starter image (`codespy-react-starter:local`, built by `scripts/build_react_starter_image.sh`). Without it the agent says React cannot be built here instead of pretending |
| `CODESPY_SANDBOX_IMAGE` | `""` | Sandbox image tag for container and connected tests |
| `GEMINI_API_KEY` | unset | Live model access; owner-managed |

Operator guides: [services setup](docs/SERVICES.md), [model runbook](docs/operator-model-runbook.md), [budget runbook](docs/operator-budget-runbook.md), [single-host runbook](docs/operator-single-host-runbook.md).

## Security model

- Source archives and repositories are untrusted input. Analysis tiers never execute uploaded code or install uploaded dependencies.
- Agent execution runs only in a sandbox tier ([ADR 0009](docs/adr/0009-execution-sandbox-tiers.md)): network disabled, read-only root, dropped capabilities, and human approval for patches and commands ([ADR 0008](docs/adr/0008-agent-runtime-and-execution-policy.md)).
- The agent's browser checks run in a throwaway container with no network and no host mounts. Only an HTML copy of the session preview and its linked files go in.
- Every HTTP route declares its required capability in the [capability matrix](docs/acceptance/capabilities.md), checked against the [security baseline](docs/acceptance/security-baseline.md) by `scripts/security_inventory.py --check`. A new module that starts a process must be added to the reviewed allowlist.
- The scanner image is hash-pinned and offline at run time (`infra/scanner`, currently Semgrep 1.190.0). Some Dependabot alerts on its pins cannot be cleared until Semgrep itself releases newer pins; see the [offline scanner record](docs/acceptance/offline-scanner.md).
- Report problems through [SECURITY.md](SECURITY.md).

## Repository layout

```text
backend/        FastAPI app, agent runtime, services, ports, adapters, Alembic migrations, pytest suites
frontend/       React + monaco-vscode-api workbench, generated API and agent types, Vitest and Playwright specs
docker/         Preview browser and browser-action images
infra/          Container definitions (sandbox, dev image, scanner, admission, analysis, React starter, single host) and Terraform (not applied)
scripts/        Local launchers, image builders, database harnesses, demos, connected test runners
tools/          TypeScript analyzer and engineering utilities
evals/          Evaluation fixtures and harness code
docs/           ADRs, acceptance records, operator runbooks, contracts
```

## Testing

### Static and unit checks

```bash
uv run --frozen --all-packages --all-groups ruff check backend
uv run --frozen --all-packages --all-groups ruff format --check backend
uv run --frozen --all-packages --all-groups mypy --config-file backend/pyproject.toml backend/app
uv run --frozen --all-packages --all-groups python scripts/security_inventory.py --check

npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend test -- --run
```

### Database-backed backend suites (needs Docker)

`scripts/phase2_db.py prepare` starts an owned PostgreSQL and writes an env file; `cleanup` removes it. See [database operations](docs/database.md) for the full recipe.

### Connected browser specs (needs Docker)

```bash
bash scripts/vscode_connected_tests.sh
```

This runs the connected Playwright specs against a local API, PostgreSQL and the built sandbox image, and cleans up its own stack. See the [connected specs record](docs/acceptance/vscode-connected-specs.md).

### Last recorded results

| Check | Result |
| --- | --- |
| `ruff check` and `ruff format --check` | Clean (1,214 files formatted) |
| `mypy` | Clean (508 source files) |
| Frontend `tsc`, `eslint`, Vitest | Clean; 555 tests in 91 files |
| Backend agent, unit, security and per-area unit suites | No failures |
| Connected specs (agent, accessibility, take-over) | 10 passed, 2 skipped by design |
| CI on `main` | Passing. CI does not build the scanner image, so its qualification tests are skipped everywhere until someone builds the image and runs them |

`backend/tests/corpus` does not collect (it imports a missing `evals.ast` module) and is not run by CI. `prettier --check` warns on 47 older files that are left alone.

## Contributing

Follow [CONTRIBUTING.md](CONTRIBUTING.md): scoped Conventional Commits (`<type>(<scope>): <imperative description>`, under 72 characters), focused pull requests, and no rewriting of published history. Release history is in the [CHANGELOG](CHANGELOG.md) and the [documentation index](docs/README.md).

---

[Contributing](CONTRIBUTING.md) · [Security policy](SECURITY.md) · [MIT license](LICENSE)
