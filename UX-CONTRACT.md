# CodeSPY interaction contract

## Product context

CodeSPY helps developers inspect admitted source, review findings and investigate
questions using traceable evidence. English is the current interface language.
The target is WCAG 2.2 AA. This contract describes interface behavior; the backend
contracts and current authorization remain authoritative for permissions and data.

## Authority and source contracts

- `backend/openapi.json`: public transport shapes and operations.
- `backend/app/security/authorization.py`: current repository and snapshot authority.
- `backend/app/contracts/memory.py`: reviewed-memory lifecycle and provenance.
- `backend/app/contracts/investigation_jobs.py`: durable job and recovery behavior.
- `backend/app/contracts/source_view.py`: safe source representations and ranges.
- `DESIGN.md`: visual intent and runtime token ownership.

Do not infer permissions, completed work or financial certainty from visual state.
Do not expose credentials, raw provider payloads or source-bearing diagnostics.

## Canonical UI Map

| Capability                    | Canonical owner                                          | Source of truth                                      | Allowed variants                                           | Verification                                              |
| ----------------------------- | -------------------------------------------------------- | ---------------------------------------------------- | ---------------------------------------------------------- | --------------------------------------------------------- |
| Appearance                    | `frontend/src/theme/ThemeProvider.tsx`                   | `frontend/src/styles/tokens.css`                     | Dark default, light; storage optional                      | Theme component and browser tests                         |
| Workspace chrome              | `frontend/src/workspace/WorkspaceShell.tsx`              | This navigation contract                             | Enabled links or explained unavailable destinations        | Shell component and browser tests                         |
| Workbench layout              | `frontend/src/workspace/useWorkbenchLayout.ts`           | Persisted explorer width, panel size and visibility  | Explorer 160-480 px, panel 80-480 px; storage optional     | Layout, splitter and workbench browser tests              |
| Editor tabs                   | `frontend/src/workspace/EditorTabs.tsx`                  | Visited views and open files; the URL hash decides   | Views and read-only source files; Delete closes a tab      | Tab component and browser tests                           |
| Command palette               | `frontend/src/workspace/CommandPalette.tsx`              | `commands.ts` plus commands passed to the shell      | Ctrl/Cmd+Shift+P or F1; never opens inside other dialogs   | Palette component and browser tests                       |
| Explorer and source           | `frontend/src/features/explorer`, `features/source`      | Snapshot inventory; redacted source-view contract    | Read-only; partial listings are disclosed                  | Tree, source and browser tests                            |
| Selection restoration         | `frontend/src/workspace/useWorkspaceSelection.ts`        | Validated URL identifiers; backend authority         | Repository, snapshot, submission, job, scan                | App restoration and browser tests                         |
| Workspace panes               | `frontend/src/workspace/panes/registry.tsx`              | The pane registry: one entry per pane                | Destinations and routing derive from the registry          | App and browser tests                                     |
| Buttons                       | `frontend/src/ui/Button.tsx`                             | `DESIGN.md`                                          | Neutral, primary, danger; pending                          | Button component tests                                    |
| Panels                        | `frontend/src/ui/Panel.tsx`                              | `DESIGN.md`                                          | Labelled section, optional actions                         | Browser checks of session recovery                        |
| Status                        | `frontend/src/ui/StatusBadge.tsx`                        | `DESIGN.md`                                          | Neutral, success, warning, danger                          | Shell and browser checks                                  |
| Global scrollbar              | `frontend/src/styles/app.css`                            | Runtime tokens                                       | Theme and forced colors                                    | Narrow browser layout checks; forced colors remain manual |
| Source editor | `frontend/src/features/editor/CodeEditor.tsx` | Redacted source-view contract | Read-only Monaco, loaded on first use; numbered lines where Monaco cannot run | Editor browser tests (origin, axe, 50,000 lines), source tests |
| Keyboard pickers | `frontend/src/workspace/Picker.tsx`, `keybindings.ts` | Snapshot inventory, structural facts of the open file | Go to file (Ctrl+P), Go to symbol (Ctrl+Shift+O), keys from one registry | Quick-open browser tests (axe, keyboard), picker unit tests |
| Editor groups and windowed explorer | `frontend/src/workspace/EditorTabs.tsx`, `features/source/SourceEditor.tsx`, `features/explorer/useRowWindow.ts` | Open files in the browser session | Draggable and keyboard-movable tabs, two editor groups (Ctrl+Backslash), explorer rows windowed past 200 | Editor group and large explorer browser tests (axe, keyboard), store unit tests |
| Find in files and agent problems | `frontend/src/features/search/SearchPanel.tsx`, `features/agent/problems.ts` | Snapshot search index, agent session events | Search tab (Ctrl+Shift+F), hits open at their line, agent problems listed under Problems | Search unit and browser tests (axe), problems unit tests |
| Evidence chips and Evidence tab | `frontend/src/features/agent/panel/ClaimChip.tsx`, `EvidenceView.tsx` | Agent session claims | Verdict as word and icon, claims grouped by kind with unknowns, cited source opens at its line, gutter marks in the editor | Evidence unit tests, agent panel browser test (axe) |
| Keyboard shortcuts | `frontend/src/workspace/KeyboardShortcuts.tsx`, `keybindings.ts` | Browser local storage | Change or reset any shortcut, conflicts refused, applied at once | Shortcut unit and browser tests (axe, reload) |
| Terminal | `frontend/src/features/terminal/TerminalPanel.tsx`, `TerminalView.tsx` | Terminal WebSocket of the agent session | Several shells as tabs, owner shown, clear, copy, kill; shells survive panel switches; F6 leaves | Terminal unit tests, browser tests (axe, stand-in socket and real API) |
| Agent panel | `frontend/src/features/agent/panel/AgentPanel.tsx` | The session's event stream, folded by `features/agent/state` | Right side bar, shown for `?agent=<id>`; Ctrl+Alt+B hides it; Esc stops a running turn | Panel component tests, `agent-slice.spec.ts` (keyboard, axe, reconnect) |
| Agent session controls | `frontend/src/features/agent/panel/Checkpoints.tsx`, `slots.tsx` | The session's event stream; the server decides what is allowed | Mode switch between turns only; restore through a shared dialog; plan mode shows no edit controls | Panel component tests, `agent-sessions.spec.ts` |
| Workspace file editor | `frontend/src/features/agent/files/WorkspaceFilesDialog.tsx` | The session workspace's file and its hash, from the server | Shared dialog; Monaco or a text box; saves against the hash the edit started from; conflicts shown as base, yours, theirs | File editor component tests, `workspace-edit.spec.ts`, connected `agent-connected-controls.spec.ts` |
| Agent markdown | `frontend/src/ui/MarkdownView.tsx` | The model's text, sanitised | The only place agent text becomes markup; https and in-app links only; no images or raw HTML | Markdown component tests with injection cases |
| Diff review | `frontend/src/features/agent/panel/DiffReview.tsx` | The proposed patch's hunks | Shared dialog; per-hunk apply, Enter accepts, Delete rejects, Alt+F5 moves | Review component tests, `agent-slice.spec.ts` |
| Existing form/table workflows | Current feature components                               | Existing feature contracts                           | Shared semantic tokens; existing transport contracts       | Feature tests and browser checks                          |
| Select/Listbox                | Native HTML select, used in panes and feature forms      | Browser/OS keyboard and popup behavior               | OS-owned popup; labels required                            | App and workbench tests                                   |
| Form                          | Native forms in panes and feature components             | Generated API constraints and local field validation | noValidate, inline correction, disabled pending submission | Upload, triage and memory tests                           |
| Scrollbar                     | frontend/src/styles/app.css                              | frontend/src/styles/tokens.css                       | Document scroll, table overflow, forced colors             | Narrow browser and layout checks                          |
| Toast                         | frontend/src/ui/InlineNotice.tsx                         | This interaction contract                            | Persistent inline notices; no ephemeral toast subsystem    | Memory and investigation tests                            |
| CRUD                          | frontend/src/api/client.ts and scoped feature components | backend/openapi.json and current authorization       | Explicit commands, request keys and recovery views         | Frontend contract tests and connected browser checks      |

New dialogs, notifications, selects and route transitions require a named shared
owner and keyboard tests before they are introduced. Do not create equivalent
screen-local owners. Existing feature controls are not automatically certified by
this foundation contract.

## Navigation and context

Section links point only to mounted, focusable headings. Unavailable views must not
start hidden operations. The shell does not fabricate repository or snapshot data;
it uses actual selected values, or states that no value is selected.

Repository, submission, job, scan and snapshot identifiers restore from validated
URL parameters. Browser history restores those selections and resets inventory
pagination; section navigation preserves local form input. The home link targets
the mounted overview rather than reloading the application. URLs never contain
source, questions or memory text. Backend authorization remains authoritative.
Browser navigation alone must not cancel durable jobs. Pane links use validated hashes; dedicated repository paths are not
implemented. The workbench's only resizable parts are the explorer and the bottom panel (separators with keyboard resizing). An agent session (`?agent=<id>`), saved investigation and finding/run identifiers also restore
from the URL, scoped to the selected repository and snapshot.

## Interaction and failure

- Buttons default to `type="button"`; submit is explicit.
- Busy buttons preserve their accessible name and prevent duplicate activation.
- Disable unavailable navigation with a visible reason; never treat UI state as authorization.
- Existing uncertain mutations keep their request/status recovery behavior.
- A session failure shows an actionable inline error and a sign-in/retry path.
- Stable loading, empty and error states must not replace the main navigation.
- Avoid native product alert/confirm/prompt dialogs; use an approved accessible shared owner.
- Critical errors remain inline rather than appearing only in a toast.

## Sensitive state

Persist only theme and other explicitly approved harmless presentation preferences.
Do not put credentials, source excerpts, retrieval queries, model prompts, memory
text or cached results in local storage. Session expiry clears private caches and unmounts the workspace. Responses started
under the previous access revision are rejected before publication. Failed scoped
reads remove previously cached data; write denial does not globally sign out. Appearance preferences do not establish a session.

## Responsive and focus behavior

The workspace uses normal document scrolling. Navigation remains visible and
labelled at narrow widths, with horizontal scrolling limited to its own strip.
Long forms and table panels keep separate scroll responsibilities. Focus styles
remain visible, including on skip links and controls. Route/pane migrations must
verify 200% zoom, keyboard access and phone layouts before being called complete.

## Dialogs, progress and bounded history

`frontend/src/ui/Modal.tsx` owns focus containment, Escape, busy dismissal guards
and return focus for drawers and dialogs. Triage is mounted per opening so a
cancelled draft cannot silently carry into a later review version. Investigation
creation saves the request; execution is explicit and may use a configured model.
Model availability describes configuration, never live access qualification.

Investigation history and events use server cursors. The timeline shows one saved
page and at most 200 recent live events, with an explicit coverage notice. Report
source correspondence describes checks at publication; it does not establish a
security conclusion or continuing source availability.

## Qualification boundary

See [workspace verification](docs/acceptance/frontend-workspace.md) for the recorded
component/browser results and remaining manual accessibility checks. This document
describes implemented design and interaction contracts, not a hosted release or
complete upload-to-investigation qualification.
