# GH-3 Git extension parity (acceptance)

Verified live (`REMOTE=1 scripts/vscode_connected_tests.sh gitParity.spec.ts`, 5 of 5 pass) over a fixture repo with two conflicting branches:
Source Control lists changes; stage, unstage, commit from the message box; discard asks first (cancel keeps, confirm restores);
create/checkout/delete branch; stash and pop; merge that conflicts shows under Merge Changes, resolved and committed with two parents;
Timeline lists file history; Source Control Graph view present.

Changes: `remoteConfigurationDefaults` in `workbenchConfig.ts` (autofetch 60 min, confirmSync, smart commit off, no parent-folder repos).
Fix: CodeSPY's own source control is not started in a dev environment, because both extension hosts name a provider `scm0` and the
workbench refused the server's Git provider (the Source Control view was empty).

Not verified / open: merge editor UI itself (the spec resolves with git after checking the editor shows conflict actions), stash drop/apply,
amend/signoff, fetch/pull/push/publish (no remote), inline blame, quick-diff gutters, multi-diff editor. A new session has no git
identity: commit fails with "Committer identity unknown" until user.name/email are set (the spec sets them per repo).
The CodeSPY Changes group is absent in dev environments; the checkpoint Timeline is kept.
