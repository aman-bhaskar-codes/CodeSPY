# GH-1: the session workspace as a real Git working tree (local slice)

Status: **partial** (2026-12-01). Code: `DevContainerSandbox` (`git=True`, `git_sources=`), `backend/app/ports/git_source.py` (`GitSource`, `GitSources`), setting `AGENT_SANDBOX_GIT=1` (dev-container mode).
Built against a repository on this machine; **nothing here talks to GitHub** (that needs the network modes and a token broker, GH-2, and an App key the code does not have yet).

## What it does
When the workspace is first materialised in a dev container with `git=True`, `/workspace` becomes a repository (git runs inside the container, from the image, never on the host):
- **With a Git source** (`GitSource(commit, local_path)`): the repository is cloned (history and all branches), its `.git` is placed in the workspace, `HEAD` is set to the snapshot's commit without touching the files the snapshot already wrote, and a branch
  `codespy/<first 8 hex of the session id>` is created and checked out. The snapshot's files must equal the commit's files: a snapshot file that differs from the commit or is not in it makes `git status` dirty and the start **fails** with
  "the workspace differs from commit <sha>: <paths>" and leaves nothing behind (the workspace is cleared so a retry starts clean). Files the snapshot left out (admission skips some) are restored from the commit so the repository is whole.
- **With no source** (an upload): `git init -b main`, `git add -A` and one commit "Imported into CodeSPY" (author `CodeSPY`), then the `codespy/<id>` branch.
- Repository hooks are off for every git command the adapter runs and in the repository's own configuration (`core.hooksPath=/dev/null`), so a hook placed in the repository does not run on a commit.
- `.git` is not part of the workspace the file API, the tools and the tree digest see (existing rule), so the analysis evidence link is unchanged. Opening the workspace again does nothing (materialising is once per sandbox).
- A remote source (`url`) is refused with a message naming GH-2; an image without git (the slim sandbox image) is refused with a clear message.

## Verified (real containers, universal dev image, fixture repository built with the host's git: 3 commits, a second branch)
6 tests in `backend/tests/agent/sandbox/test_git_workspace.py`: the clone has the history (`main` log, the other branch), `HEAD` equals the snapshot's commit, branch `codespy/<id>`, a clean `git status`, hooks off, the files and their listing are exactly the snapshot's and no staging folder is left;
a second materialise changes nothing and a failing `pre-commit` hook does not stop a commit; a binary left out of the snapshot is restored and the tree is clean; a snapshot with a changed file, and one with a stray file, are both refused with the commit named and no workspace left;
an upload gets one commit "Imported into CodeSPY" by `CodeSPY` on its own branch with its files tracked; without the feature there is no `.git`, and a remote source is refused. The whole sandbox suite (with the dev container, network, home, preview and server tests) passes on this image;
settings test for `AGENT_SANDBOX_GIT`. Also fixed on the way: session networks left behind by a test run are now removed by `reap()`.

## Not done (differs from the plan's GH-1)
- **No real remote clone:** the plan's `git clone --filter=blob:none --no-checkout https://github.com/<owner>/<repo>.git` with a one-time network allowance, credentials from the broker (GH-2), a partial clone and a "Fetch more history" command. The local clone copies the whole repository.
- **No Git source provider is wired**: nothing yet says which repository an admitted snapshot came from (the import path stores the GitHub repository and commit, but no code turns that into a `GitSource`); every session therefore takes the upload path until that is built.
- The commit author for the upload path is `CodeSPY`; the person's identity (G7) and the optional `Co-authored-by` trailer are not set up. Uploads are not given a `.gitignore`.
- Git's `status --porcelain` is the equality test, so the check is by content as Git sees it (line-ending and mode settings of the repository apply); a repository with attributes that rewrite files on checkout was not tried. Submodules, LFS (G9) and very large repositories were not tried.
- The base `DockerSandbox` (one container per command) has no Git workspace; only the dev container does.
