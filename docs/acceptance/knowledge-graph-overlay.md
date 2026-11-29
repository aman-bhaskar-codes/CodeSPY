# Knowledge graph overlay for the agent's own edits

The published graph describes the repository as the session started. As the agent edits, the graph the agent asks about
now follows those edits ([queries](knowledge-graph-queries.md), [tools](agent-graph-tools.md)).

## What it does

For each file the session added, changed or deleted (found by comparing the workspace's file hashes with the base
snapshot's, the same way `git_status` does) the graph is rebuilt with that file's facts replaced:

- **Changed or added file:** read from the workspace and extracted again in an isolated process (`facts_process`, a
  five-second deadline, the same extractors as the analysis, static only); its new declarations, calls, imports and
  entrypoints appear and resolve against the rest of the repository, and the declarations it no longer has disappear.
  Its nodes carry `overlay: modified` or `added`, shown by every tool as "[modified in this session]".
- **Deleted file:** its declarations and every edge to them are gone.
- **Could not be refreshed** (more than 40 changed files at once, a file over 2 MiB or unreadable, an extraction
  failure): it keeps its old nodes, marked `stale`, shown as "[stale: ... read it]" so the model reads the file.
- **Not source** (a README, a lock file): ignored.
- **Structural source** (a published code property graph, which cannot be rebuilt here): every node in a changed file is
  marked stale; nothing is re-read.
- `arch_overview` says how many session files were re-read, removed and stale.

Published analyses are never modified: the overlay is built in memory from the workspace, cached for as long as the
workspace's changed-file hashes are the same, and thrown away with the session's graph port. Two sessions of one
repository never see each other's edits. A session with no edits gets the published graph itself.

## Deviation from the plan

The plan stored overlay marks in a `kg_overlays` table and extracted into overlay analysis runs. Because the facts graph is
already built per session from stored facts, the overlay is derived from the workspace instead: no table, no migration,
nothing to retain or clean up, and the workspace revisions (already persisted and retained with the session) are the
single source of truth. The cost is that each change to the workspace costs a rebuild of the graph (the corpus
repositories build in 30 to 260 ms) instead of an incremental update.

## Checks

`backend/tests/knowledge_graph/test_overlay.py`: new declarations and calls resolve against old code; added and deleted
files; the refresh limit, an unreadable file and a failing extraction leave stale nodes; non-source files ignored and
base facts unchanged; deterministic; only changed files are read; a structural graph is marked without altering the
published one; the real isolated extractor works. `test_overlay_session.py` (through the agent's graph port and tools):
edits show, deletions disappear, later edits are picked up, another session sees none of it, and a quiet session gets the
published graph. `test_graph_tools.py`: the runner attaches the session's files to the graph port.

## Not done

- No incremental update: every change rebuilds the graph for the session (bounded by 40 re-read files).
- A deleted file's nodes vanish, but stale old nodes in other files that called it are not rewritten except through the
  rebuild's own call resolution.
- The overlay is not offered to the HTTP routes (they have no session); only the agent sees it.
- The tools' prompt (`coding_agent/v3`) does not mention the stale marks; the marks themselves explain what to do.

## Security review note

The overlay reads the session's own workspace files through the sandbox port (paths come from the workspace's file
listing, not from a client) and hands the bytes, at most 2 MiB each and 40 files per rebuild, to the isolated extractor.
It adds no new process site (the extractor is the existing allowlisted `facts_process`) and one new file-access module in
the security inventory, reviewed and recorded in its baseline.
