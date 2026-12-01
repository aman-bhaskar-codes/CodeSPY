# VSC-7: the agent in the VS Code shell

Status: **partial**. The live agent runs inside the workbench's secondary side bar (the plan's V6b), and the whole journey was driven by hand. The VS Code
Chat-pattern features (V6a: chat participant, native tool confirmation, chat edits, mode and model pickers), the budget status bar item and approval
notifications are not built.

## Built
`frontend/src/vscode/views/agentView.tsx`: when the address names a session (`?session=&repo=&snapshot=`) the view mounts the same connector and panel the classic
shell uses (`AgentConnector`, `AgentPanelSlot`): the event stream with resume by sequence, messages, Plan and Act, approvals (Allow once, Always allow, Deny), hunk review with
the side-by-side diff, checkpoints (Compare, Restore), the budget meter and the review dialog. Commands carry the signed-in person's CSRF token. With no session in the
address the view still shows the recorded session (fixture and tests).

## Driven live (local API with the scripted demo agent, workbench dev server)
Open the secondary side bar, send "Fix the token lifetime off by one": the agent read files, **proposed 2 files and 3 hunks**, and waited ("Waiting for your approval", $0.01 of $5.00).
**Review changes** opened the hunk dialog with the diff; **Apply 3 of 3 hunks** wrote the change (the workspace file on the server now holds the fix); the agent asked to run
`pytest` (**Allow once**), the tests ran, and the panel showed "3 passed" and "All the tests pass", with Compare and Restore on the checkpoint and the budget at $0.02. That is the plan's
acceptance script (read, patch, approve hunks, run tests, claims) inside the new shell, except the keyboard-only run.

## Not done
- **V6a features**: the chat participant, native tool confirmation, chat edits with per-hunk Keep and Undo in VS Code's diff editor, the mode and model pickers, `#file` and
  `#selection` attachments, inline chat. The panel is still the React one; the review dialog is the React dialog, not VS Code's diff editor.
- The status bar budget item with a hover breakdown and the 80% warning; notifications for approvals when the view is hidden.
- Source links from claims (`OpenSourceContext`) are not wired to the workbench, so a claim chip does not open the file there.
- The React panel and dialog still use the `--cs-*` tokens, not `--vscode-*` theme variables (VSC-8).
- The keyboard-only run, and a Playwright spec for any of this; the browser check was by hand against the demo agent, not a real model.
- The agent view is hidden until the secondary side bar is opened.
