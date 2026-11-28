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

## Limits

- **The server side does not exist yet.** The scripted agent serves checkpoints, restore, plan mode, mode changes and the session
  list; the real backend serves none of them. They need: checkpoint creation and restore (files, conversation, both), plan mode
  with plan approval, `POST /agent-sessions/{id}/mode`, and `GET /agent-sessions`. Until then the sessions list is empty on a
  real server and the other controls report what the server answers.
- **The model is chosen when a session starts.** Changing it during a session needs a server route.
- **Compare shows paths, not diffs:** the stream carries which files changed in each revision, not their content.
- **In the scripted agent, a restore is cosmetic:** it emits the events but the script's own state only partly rewinds.
- The budget meter already shows the settled cost against the limit; showing reserved cost comes with the cost reservation.
