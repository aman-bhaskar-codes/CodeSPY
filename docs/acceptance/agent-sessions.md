# Acceptance: sessions, checkpoints, mode and model in the agent panel

Scope: the panel's controls around a session, built against the scripted agent. The panel is in
[the agent panel](agent-panel.md); how it talks to a server is in [the agent client and the server](agent-client-connection.md).

## What exists

| Part                                                                                         | Where                                                                     |
| -------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------- |
| Mode switch (Plan, Act), between turns only                                                  | `frontend/src/features/agent/panel/AgentPanel.tsx`                        |
| Plan card with Approve plan and Reject plan                                                  | `panel/cards.tsx`                                                         |
| Plan mode offers no review, apply or allow control; a stray edit can only be rejected        | `panel/cards.tsx`, `panel/Composer.tsx`                                   |
| Checkpoint cards with Compare and Restore (files, conversation or both)                      | `panel/Checkpoints.tsx`                                                   |
| Sessions list, model choice and mode choice when starting; a way back to the list            | `features/agent/slots.tsx`, `agentLocation.ts`                            |
| Commands: set mode, restore checkpoint, list sessions, start with a model profile            | `features/agent/commands.ts`                                              |
| Scripted agent: plan mode turn, plan approval, checkpoints, restore, session list, fresh ids | `features/agent/fake/codingScenario.ts`, `frontend/fixtureAgentPlugin.ts` |

## Checks

- **Plan mode never shows edit controls:** with a plan-mode session holding a patch approval and the plan itself, there is no
  Review changes, Apply or Allow once button anywhere in the panel (component and browser tests). Acting is possible only
  after the plan is approved, which switches the session to act mode.
- **Restore flows for files, conversation and both:** each sends its scope after a confirmation dialog that starts on Files,
  can be cancelled, is closed while the agent works (with the reason), reports a refusal in the dialog, and shows
  "restored: <scope>" on the checkpoint afterwards.
- **Compare** lists the files changed after the checkpoint, or says that none have.
- **Mode** changes only between turns; the control is disabled while the agent works and says why; a refusal is reported.
- **Sessions:** the list shows title, mode and state; Open follows the address; Back returns to the list; starting sends the
  chosen model profile and mode.
- **Accessibility:** axe finds no violations with the plan waiting for approval, the compare dialog, the restore dialog, and the
  start panel with its list.
- 269 unit tests and 42 browser tests pass; typecheck, lint and build are clean. The first bundle moves from 526.28 to 526.83 kB.

## Server side

The backend now serves these (migration `0054_agent_checkpoints`; tests need PostgreSQL):

- **Sessions list:** `GET /api/v1/agent-sessions?repository_id=&limit=` returns the caller's own sessions, newest first, with
  title (the first message), mode, state, cost and ids. Another principal's or organisation's sessions never appear.
- **Mode:** `POST /agent-sessions/{id}/mode` switches plan and act between turns (409 while the agent works).
- **Plan mode with plan approval:** in plan mode the agent reads and calls `propose_plan`; the session parks on an approval of
  kind plan; approving emits `plan.decided` then `session.mode.changed` (act) and the same turn continues with the act tools;
  rejecting leaves plan mode and tells the model. The coding prompt moved to a new version for this; the old one is unchanged.
- **Checkpoints:** after every revision the agent makes (an applied patch or a command's file changes) a sandbox checkpoint is
  taken and `checkpoint.created` follows the `workspace.revision` event. The sandbox reference is stored encrypted.
- **Restore:** `POST /agent-sessions/{id}/checkpoints/{checkpointId}/restore` with `files`, `conversation` or `both`, only
  between turns (409 otherwise, 404 for an unknown checkpoint). Files go back and are recorded as a user revision; a
  conversation restore hides what followed the checkpoint from the model.

## Limits

- **The browser has run all of it against the real API:** the connected story (start, partial patch, tests, reload), plan mode
  with approval, checkpoint compare and restore, and the sessions list. The model there is a rule-based stand-in; a real model
  has not been connected.
- **Restore runs as the broker or app database role,** not the API role, which has no right to write workspace revisions.
- **The folded session state still lists messages a conversation restore hid;** only what the model sees is rewound. The panel
  shows the full history.
- **The model is chosen when a session starts.** Changing it during a session needs a server route.
- **Compare shows paths, not diffs:** the stream carries which files changed in each revision, not their content.
- **In the scripted agent, a restore is cosmetic:** it emits the events but the script's own state only partly rewinds.
