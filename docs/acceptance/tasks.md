# DE-7: tasks and problem matchers (first slice)

Status: **partial** (2026-12-01). Code: `frontend/src/vscode/services.ts` (task service in dev-environment mode), `frontend/package.json` (`@codingame/monaco-vscode-task-service-override` 40.1.1,
installed with the owner's approval), spec `frontend/tests/vscode/remote/tasks.spec.ts`.

## What changed
With a dev environment the workbench now loads VS Code's task service and scans the server's built-in extensions (`scanRemoteExtensions`), so the Tasks commands exist and run in the container's
terminal, and the server's task and problem-matcher contributions (npm, TypeScript, Grunt, Gulp, Jake) are known to the workbench. Without a dev environment nothing changes (no task service).

## Verified (real container with the universal dev image, `REMOTE=1 scripts/vscode_connected_tests.sh`)
- A `shell` task from `.vscode/tasks.json` runs in the container (the file it writes appears in the workspace folder).
- An `npm`-type task (`npm: test`, resolved by the server's npm extension) runs `npm test` in the container.
- A custom problem matcher on a task turns its failing output (`src/a.ts:3:7: error: bad thing here`) into an entry in the Problems view.
- With the server's extensions loaded, the page still makes **no request to another site** (new spec). 12 of 12 remote specs and all 15 original specs pass; 93 frontend unit tests pass.

## Not done / found
- **Detected tasks:** the picker lists task types (grunt, gulp, jake, npm, typescript) and "Show All Tasks...", but I could not make the flat list show the detected `npm: test` script
  (`package.json` scripts) or any detected `tsc` task, in the automated run or by hand; the cause is unknown (the npm extension's detection may not be producing tasks for the remote folder, or it is
  slow). Only tasks written in `tasks.json` were verified, which is why the npm test uses an npm-type configured task.
- **`$tsc` and other built-in matchers** were not tried (only an inline matcher); no `tsc` project was built.
- The plan's "agent `run_tests` results also appear as a task run" is **not** built. A task asks what to scan the output for when it has no matcher; that prompt was not driven.
- The extensions the server ships with (git, github, github-authentication, microsoft-authentication, merge-conflict, npm, typescript, the language features) are now active in dev-environment mode. Nothing was checked
  about their settings, their authentication providers, or their resource use beyond "no outside request in 5 seconds"; the Git extension is the one GH-3 will build on.
- Task terminals use the VS Code terminal; panel focus, task re-run and restart were not tested.
