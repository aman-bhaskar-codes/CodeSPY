# CodeSPY Documentation Index

## Architecture Decision Records (ADRs)

- [ADR 0001: Setup boundaries](adr/0001-setup-boundaries.md)
- [ADR 0002: Persistence](adr/0002-persistence.md)
- [ADR 0003: Structural analysis](adr/0003-structural-analysis.md)
- [ADR 0004: AST facts](adr/0004-ast-facts.md)
- [ADR 0005: Bedrock runtime](adr/0005-bedrock-runtime.md)
- [ADR 0006: Architecture report](adr/0006-architecture-report.md)
- [ADR 0007: Report narrative](adr/0007-report-narrative.md)
- [ADR 0008: Agent runtime and execution policy](adr/0008-agent-runtime-and-execution-policy.md)
- [ADR 0009: Execution sandbox tiers](adr/0009-execution-sandbox-tiers.md)
- [ADR 0010: Workbench and editor architecture](adr/0010-workbench-and-editor-architecture.md)
- [ADR 0011: Adopt VS Code workbench](adr/0011-adopt-vscode-workbench.md)
- [ADR 0013: Repository knowledge graph](adr/0013-repository-knowledge-graph.md)
- [ADR 0014: Dev environment and VS Code server](adr/0014-dev-environment-vscode-server.md)
- [ADR 0016: Git and GitHub in the dev environment](adr/0016-git-and-github-in-dev-environment.md)
- [ADR 0017: Reverse engineering binaries](adr/0017-reverse-engineering-binaries.md)

## Acceptance Records

### VS Code Workbench & Connected Specs
- [Shell preference flag](acceptance/vscode-shell-flag.md)
- [File systems](acceptance/vscode-file-systems.md)
- [Open Folder and Clone](acceptance/vscode-open-folder.md)
- [Search and Quick Open](acceptance/vscode-search.md)
- [Settings and keybindings](acceptance/vscode-settings.md)
- [Agent panel](acceptance/vscode-agent.md)
- [Views and sessions](acceptance/vscode-views.md)
- [Source Control](acceptance/vscode-scm.md)
- [Editor behavior](acceptance/vscode-editor.md)
- [Terminal](acceptance/vscode-terminal.md)
- [Themes](acceptance/vscode-themes.md)
- [File icons](acceptance/vscode-icons.md)
- [Storage scrub](acceptance/vscode-storage.md)
- [Connected Playwright specs](acceptance/vscode-connected-specs.md)

### Dev Environment & Remote Gateway
- [Dev container](acceptance/dev-container.md)
- [Remote gateway](acceptance/remote-gateway.md)
- [Git and GitHub inventory (GH-0)](acceptance/gh-0-inventory.md)
- [Terminal fallback](acceptance/terminal-fallback.md)
- [Docker sandbox](acceptance/docker-sandbox.md)
- [Sandbox port](acceptance/sandbox-port.md)

### Knowledge Graph & SCIP
- [Knowledge graph baseline](acceptance/knowledge-graph-baseline.md)
- [Symbols and calls](acceptance/symbols-and-calls.md)
- [Knowledge graph queries](acceptance/knowledge-graph-queries.md)
- [Graph quality](acceptance/graph-quality.md)
- [Entrypoints and features](acceptance/features.md)
- [Repository map](acceptance/repo-map.md)
- [Knowledge graph overlay](acceptance/knowledge-graph-overlay.md)
- [Knowledge graph scale](acceptance/knowledge-graph-scale.md)
- [Precise SCIP index](acceptance/precise-index.md)
- [Agent graph tools](acceptance/agent-graph-tools.md)

### Agent Runtime & Tools
- [Agent runtime](acceptance/agent-runtime.md)
- [Agent protocol](acceptance/agent-protocol.md)
- [Agent protocol client](acceptance/agent-protocol-client.md)
- [Agent loop](acceptance/agent-loop.md)
- [Agent client connection](acceptance/agent-client-connection.md)
- [Agent read tools](acceptance/agent-read-tools.md)
- [Agent edit tools](acceptance/agent-edit-tools.md)
- [Agent exec tools](acceptance/agent-exec-tools.md)
- [Agent explorer](acceptance/agent-explorer.md)
- [Agent panel](acceptance/agent-panel.md)
- [Agent sessions](acceptance/agent-sessions.md)
- [Agent context](acceptance/agent-context.md)
- [Agent evaluation](acceptance/agent-evaluation.md)
- [Agent Gemini adapter](acceptance/agent-gemini.md)
- [Agent limits](acceptance/agent-limits.md)
- [Agent retention](acceptance/agent-retention.md)
- [Agent audit and kill switch](acceptance/agent-audit-and-kill-switch.md)

### Security & Usage
- [Capabilities matrix](acceptance/capabilities.md)
- [Execution boundary](acceptance/execution-boundary.md)
- [Security baseline](acceptance/security-baseline.md)
- [Usage ledger](acceptance/usage-ledger.md)
- [Content Security Policy](acceptance/content-security-policy.md)

### Architecture Reports, Investigations & Core Platform
- [Architecture report](acceptance/architecture-report.md)
- [AST facts](acceptance/ast-facts.md)
- [Report narrative](acceptance/report-narrative.md)
- [Bedrock runtime](acceptance/bedrock-runtime.md)
- [Dense index publication](acceptance/dense-index-publication.md)
- [Frontend workspace](acceptance/frontend-workspace.md)
- [Investigations](acceptance/investigations.md)
- [Reviewed memory and context](acceptance/reviewed-memory-context.md)
- [MCP integration](acceptance/mcp-integration.md)

### Building Projects with the Agent
- [Agent versatility: what is built and what is proven](acceptance/agent-versatility-v2.md) (start here for status; the IDE is not qualified)
- [New Project](acceptance/new-project.md)
- [Interactive preview actions (browser checks)](acceptance/browser-actions.md)
- [Workflow routing evaluation](acceptance/workflow-routing.md)
- [Built-in workflow guides](acceptance/workflow-skills.md)
- [Agent terminal](acceptance/agent-terminal.md)
- [Ports and preview](acceptance/ports-preview.md)
- [Network modes](acceptance/network-modes.md)
- [Persistent home](acceptance/persistent-home.md)
- [Dev image](acceptance/dev-image.md)
- [Workspace editing](acceptance/workspace-editing.md) and [user edit attribution](acceptance/user-edit-attribution.md)
- [Tasks](acceptance/tasks.md)
- [Demo UI punch list](acceptance/ui-punch-list.md)

### Git and GitHub in the Workspace
- [Git workspace](acceptance/git-workspace.md)
- [Git token broker](acceptance/git-token-broker.md)
- [Git extension](acceptance/git-extension.md)
- [GitHub URL import](acceptance/github-url-import.md)

### Reverse Engineering, Scanning & Findings
- [Binary analysis](acceptance/binary-analysis.md)
- [Ingestion](acceptance/ingestion.md)
- [Scanner admission](acceptance/scanner-admission.md)
- [Offline scanner](acceptance/offline-scanner.md)
- [Offline dependencies](acceptance/offline-dependencies.md)
- [Durable findings](acceptance/durable-findings.md) and [findings materialization](acceptance/findings-materialization.md)
- [Supply chain](acceptance/supply-chain.md)
- [Source reading](acceptance/source-reading.md), [retrieval boundaries](acceptance/retrieval-boundaries.md), [graph retrieval](acceptance/graph-retrieval.md)
- [Review queries](acceptance/review-queries.md), [evidence UX](acceptance/evidence-ux.md)
- [Model connections](acceptance/model-connections.md) and [model accounting](acceptance/model-accounting.md)

### Index Storage
- [Index interface](acceptance/index-interface.md), [storage](acceptance/index-storage.md), [jobs](acceptance/index-jobs.md), [materialization](acceptance/index-materialization.md), [reads](acceptance/index-reads.md), [runtime](acceptance/index-runtime.md)
- [Native vector storage](acceptance/native-vector-storage.md)

### Workbench Details
- [Editor groups](acceptance/editor-groups.md), [source editor](acceptance/source-editor.md), [workspace panes](acceptance/workspace-panes.md)
- [Quick Open](acceptance/quick-open.md), [search and problems](acceptance/search-and-problems.md), [keyboard shortcuts](acceptance/keyboard-shortcuts.md), [terminal panel](acceptance/terminal-panel.md)
- [Curated extension gallery](acceptance/extension-gallery.md)

### Delivery Records
- [Production entrypoint](acceptance/production-entrypoint.md)
- [Proof of work](acceptance/proof-of-work.md)
- [MVP Day 1 and 2](acceptance/mvp-day1-2.md)
- [Architecture blueprint](acceptance/architecture-blueprint.md)

## Runbooks & References
- [Architecture overview](architecture/README.md)
- [Database operations](database.md)
- [Services setup](SERVICES.md)
- [Toolchain](TOOLCHAIN.md)
- [Operator model runbook](operator-model-runbook.md)
- [Operator budget runbook](operator-budget-runbook.md)
- [Operator investigation runbook](operator-investigation-runbook.md)
- [Operator MCP runbook](operator-mcp-runbook.md)
- [Single-host demo runbook](operator-single-host-runbook.md)
- [Finding support](finding-support.md), [scan status](scan-status.md), [source reading](source-reading.md), [triage and pagination](triage-and-pagination.md)
