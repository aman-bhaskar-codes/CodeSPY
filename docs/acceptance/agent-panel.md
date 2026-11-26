# Acceptance: the agent panel

Scope: the first clickable agent in the workbench, built against a scripted agent served by the fixture dev server.
Events and commands follow the [agent event protocol](agent-protocol.md); the client state is described in
[agent protocol client](agent-protocol-client.md); architecture is in
[ADR 0010](../adr/0010-workbench-and-editor-architecture.md).

## What exists

| Part                                                                                    | Where                                                              |
| --------------------------------------------------------------------------------------- | ------------------------------------------------------------------ |
| Right-hand side bar, status bar item, bottom panel tab "Agent log", Ctrl+Alt+B, F6 stop | `frontend/src/workspace/WorkspaceShell.tsx`, `useWorkbenchKeys.ts` |
| Panel: timeline, message, tool, approval, diff, test, plan and error cards, message box | `frontend/src/features/agent/panel/`                               |
| Review of a patch hunk by hunk, with Monaco's diff editor                               | `panel/DiffReview.tsx`, `panel/MonacoDiff.tsx`                     |
| Sanitised markdown for agent text (the only place it becomes markup)                    | `frontend/src/ui/MarkdownView.tsx`                                 |
| Commands (message, approval, patch decision, interrupt)                                 | `frontend/src/features/agent/commands.ts`                          |
| Loaded on demand when the address has `?agent=<id>`                                     | `useAgentWorkbench.tsx`, `slots.tsx`                               |
| Scripted agent: the fix-the-failing-test session, interactive                           | `features/agent/fake/codingScenario.ts`, `fixtureAgentPlugin.ts`   |

## Try it

```
cd frontend && npm run dev:fixture
curl -X POST http://127.0.0.1:5192/__fake-agent/start/coding
# open http://127.0.0.1:5192/?agent=10000000-0000-4000-8000-0000000000c1
```

## The script

The person asks the agent to fix the failing test. The agent reads two files and proposes a patch of three hunks in two
files. The person reviews it, leaves out one hunk and applies two. The agent asks to run `npm test`; the person chooses
Always allow. The output streams (1 failed, 11 passed) and appears in the agent log. The agent proposes a follow-up patch,
the person applies it, the tests run again without asking (the rule covers them), 12 pass, and the agent answers with two
evidence chips. The same panel handles rejecting the patch, denying the command, stopping with Esc, and a dropped stream.

## Checks

1. **Keyboard only:** the whole script runs by F6, Tab, Enter, Delete and Ctrl+Enter, with no mouse
   (`tests/e2e/agent-slice.spec.ts`, first test). The page raises no error or console error.
2. **Accessibility:** axe finds no WCAG A or AA violations in the empty panel, the approval state, the review dialog (with
   Monaco's diff editor), a failing test with output in the panel, and the finished state. Axe found two problems in the diff
   editor on the way (unnamed inputs, a keyword colour at 3.8:1), both fixed in the editor setup.
3. **A forced disconnect mid-stream resumes without duplicated text:** the stream is cut while the first message is being
   written; the client reconnects after the last sequence it saw, and every message, tool card and approval appears once.
4. **Esc stops a working agent** and opens the message box again; **Ctrl+Alt+B** hides and shows the panel, and F6 skips it
   while hidden.
5. **Markdown cannot inject:** scripts, handlers, iframes, svg, images, styles and `javascript:`, `data:`, `http:` and
   protocol-relative links are all removed in tests; code is shown as text.
6. **The first bundle barely moves:** main script 521.76 to 525.23 kB (152.95 kB gzip); the agent is a separate 158 kB (65 kB
   gzip) chunk loaded only for a session.
7. Unit tests: 219 pass. All 35 fixture browser tests pass.

## Decisions and limits

- **The review is a dialog, not an editor tab.** The shared dialog owns focus and Esc; a tab comes with editor groups.
- **Patch decisions use `POST /agent-sessions/{id}/patches/{patchId}`** with `{decision, hunks}`, the contract the backend
  already defines (`AgentPatchDecisionV1`). The backend does not serve that route yet, and the approval route takes only
  approve or reject, so applying a subset of hunks needs backend work before the panel can be connected to it.
- **Commands run against the fixture server only for now;** connecting to the real backend, including session creation, is the
  next step. A session is addressed by `?agent=<id>`; no way to start one from the page exists yet.
- The agent log is plain read-only text; a terminal emulator comes with the terminal work.
- Not in this step: mode switch, model picker, checkpoints, sessions list, inline evidence in the editor.
- The content security policy is still not verified (see the source editor note).
