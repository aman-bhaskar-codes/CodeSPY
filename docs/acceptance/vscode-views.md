# VSC-8: CodeSPY views in the VS Code shell

Status: **partial**. The React surfaces now follow the workbench theme, and an Agent Sessions view exists. Evidence, Findings, Investigations and Architecture
views, and the Report, Graph, Finding and Investigation editors, are not built.

## Built
- **Theme bridge** (`frontend/src/vscode/theme/bridge.css`, loaded only by the workbench's views): each `--cs-*` token is read from the matching `--vscode-*` theme variable
  (canvas, panel, raised surface, borders, text, muted, action colours and their hover and ink, success, warning, danger and their backgrounds, focus, scrollbar, fonts), with the
  old value as the fallback. Spacing, type scale and radius stay CodeSPY's. The classic shell never loads it. In the running workbench the agent panel's colours now come from the
  active theme instead of its own palette.
- **Agent Sessions view** (`views/sessionsView.tsx`, `views/sessionRows.ts`): its own activity-bar entry (with a CodeSPY icon, `theme/sessions.svg`) listing the person's sessions: title (or
  `Session <id>`), a state (needs approval, running, idle, stopped, failed), mode, settled cost and age. Sessions waiting on the person come first, then newest first; it refreshes every
  10 seconds; choosing one reloads the workbench onto that session's workspace. `SessionSummary` gained the repository and snapshot ids the server already sent.
- Tests: 3 unit tests for the row logic (ordering, titles, cost and age, openability); the whole suite (399), typecheck and lint pass.

## Evidence and Agent Output panel views (added)
- `views/agentPanels.tsx` registers two panel views beside Problems, Output and Terminal (they sit under the panel's "..." menu until pinned): **Evidence** (the session's claims grouped
  by kind, from the existing `EvidenceView`) and **Agent Output** (the commands the agent ran and their output, from `AgentLog`). With no session in the address they say so.
- `views/sessionConnector.tsx`: one connector per page, started at boot, so the stream and the claims in the editor gutter stay current whichever views are open; the Agent panel no longer owns it.
- `views/openInWorkbench.ts`: a claim chip or evidence row now opens the workspace file at its line in the workbench editor (it was inert there before).
- Driven live: after the agent's run (patch applied, tests allowed) the Evidence view opened themed and read "The agent has made no claims yet" (the scripted demo agent makes none), and
  Agent Output showed `$ pytest` and `3 passed in 0.03s`.

## Driven live
With two sessions on the local API, the Agent Sessions view listed both ("New session", idle, Act and Plan, $0.00); choosing the second reloaded the workbench onto it (the session id in the
address changed and the workbench came back ready).

## Not done
- The plan's "needs approval" badge on the view container's icon, and a tree-view look (this is a list rendered with React inside a custom view, not a native VS Code tree).
- Findings, Investigations and Architecture views; the Report, Graph, Finding, Investigation, Retrieval and Structure editors as editor panes; gutter claims as editor
  decorations (the gutter markers still come from the connector as in the classic shell). The existing React workbenches for those are not mounted in the workbench yet (only the demo report editor from the spike exists).
- Only the agent view and dialog were checked against the theme; other React components were not reviewed against a light theme, and the bridge assumes dark fallbacks.
- No axe check of the new view, and no Playwright spec.
- Claim rows were not seen in the Evidence view and the open-at-line action was not clicked live: the demo agent produces no claims. Both are covered only by the existing component tests and by typecheck.
