# Execution boundary (SEC-2)

ADR 0008 decision 1: uploaded source runs only inside an execution sandbox tier. It never runs in the API, worker,
analyzer or scanner processes, and analysis tiers never execute uploaded source or install uploaded dependencies.
`backend/tests/security/test_execution_boundary.py` makes that rule fail loudly instead of depending on review.

## What it checks

- It reads every module under `backend/app` with Python's `ast` and finds each way of starting a process, by the
  real names (aliases and `from` imports included): `subprocess`, `pty`, `os.system`, `os.popen`, `os.fork*`,
  `os.posix_spawn*`, `os.spawn*`, `os.exec*`, `asyncio.create_subprocess_exec` and `_shell`, loop
  `subprocess_exec` and `subprocess_shell`, and imports by a computed name (`__import__`, `importlib.import_module`).
- A module that does so must be in `process_allowlist.toml`, with the kind of thing it does (`allows`), what runs
  (`what_runs`), whether it executes uploaded code, and a reason of at least 40 characters. A listed module that
  gains a kind it was not reviewed for fails.
- Every allowlist entry must still exist and still need its entry.
- `executes_uploaded_code = true` is allowed only under `app/adapters/sandbox/`, and a `sandbox container` entry is
  allowed only there.
- A module that calls `subprocess.run` and is not on the list fails (tested on a fixture source).

## Reviewed today (ten modules)

| Module | What it does |
|---|---|
| `adapters/sandbox/docker.py`, `docker_terminal.py` | The only modules that run uploaded code: sandbox containers (no network, no capabilities, bounded) |
| `adapters/typescript.py`, `scanners/process.py` | Pinned local tools on admitted files; no uploaded commands or configuration |
| `admission/process.py`, `analyzers/runner.py`, `analyzers/facts_process.py`, `analyzers/syntax_process.py` | Pinned analysis tools; read and parse text, never execute it |
| `analyzers/facts/__init__.py`, `analyzers/registry.py` | Import an in-repo module chosen from a fixed table (a computed name) |

Run: `uv run --frozen --all-packages --all-groups pytest -c backend/pyproject.toml backend/tests/security/test_execution_boundary.py -q` (18 pass).

## Limits

- It looks at what each module can do, not what it is called with: that the arguments are trusted is a review
  item, recorded in each entry's reason, and covered by SEC-0.
- `ctypes`, `multiprocessing`, and starting a process through a library other than the standard one are not
  scanned. A new dependency that wraps process creation would need its own rule.
