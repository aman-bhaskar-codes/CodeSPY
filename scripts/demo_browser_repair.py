"""The browser-repair demo on a throwaway local stack, with a recorded model or live Gemini.

    python scripts/demo_browser_repair.py --replay            no key, no model call: the turns below
    CODESPY_LIVE_GEMINI=1 GEMINI_API_KEY=... python scripts/demo_browser_repair.py --live

New Project admits a blank workspace; the agent builds a small full-stack task tracker, starts the
preview, proves a deliberately seeded "Open filter" bug with a browser batch, patches it and proves
the fix, while Chrome (the connected spec ``browser-repair-gemini.spec.ts``) answers each approval.
Needs Docker, the images ``codespy-dev-universal:dev``, ``codespy-preview-browser:local`` and
``codespy-preview-actions:local``, a built workbench server in ``work/reh-built-dir`` and Chrome.
Add ``--record`` to keep a video of the browser. Live mode sends content to Google (the free tier lets
Google use it to improve its products): use synthetic projects only.

The process starts itself again (with ``--serve``) as the local API; everything it starts is removed.
"""

import argparse
import asyncio
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import types
import uuid
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from app.db import phase2_guard

from scripts import phase2_db

PROJECT = "codespy-browser-repair"
IMAGE = "codespy-dev-universal:dev"
MODEL_CONTEXT = "AGENT_WORKFLOW_ROUTING"
THINK_SECONDS = 2.0

SERVER_PY = """import json
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOCK = threading.Lock()
DB = sqlite3.connect("tasks.db", check_same_thread=False)
DB.execute("create table if not exists tasks (id integer primary key, title text, done integer)")


class Handler(BaseHTTPRequestHandler):
    def send(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/api/health":
            return self.send(200, {"ok": True})
        if self.path == "/api/tasks":
            with LOCK:
                rows = DB.execute("select id, title, done from tasks order by id").fetchall()
            return self.send(200, [{"id": i, "title": t, "done": bool(d)} for i, t, d in rows])
        self.send(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/api/tasks":
            return self.send(404, {"error": "not found"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        except ValueError:
            return self.send(400, {"error": "invalid json"})
        with LOCK:
            if "id" in body:
                DB.execute("update tasks set done = ? where id = ?", (int(bool(body.get("done"))), body["id"]))
            else:
                title = str(body.get("title", "")).strip()
                if not title:
                    return self.send(400, {"error": "title required"})
                DB.execute("insert into tasks (title, done) values (?, 0)", (title,))
            DB.commit()
        self.send(201, {"ok": True})

    def log_message(self, *args):
        pass


ThreadingHTTPServer(("127.0.0.1", 8001), Handler).serve_forever()
"""

INDEX_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Task tracker</title>
<style>body{font:16px system-ui;margin:2rem;max-width:34rem}li{margin:.4rem 0}input,select,button{font:inherit}</style>
</head><body>
<h1>Tasks</h1>
<div><input id="title" aria-label="Task" placeholder="Task"> <button id="add" type="button">Add task</button></div>
<p><label>Filter <select id="filter" aria-label="Filter"><option value="all">All</option><option value="open">Open</option></select></label></p>
<ul id="list"></ul>
<script>
const list = document.getElementById("list");
const filter = document.getElementById("filter");
let tasks = [];
async function load() { tasks = await (await fetch("/api/tasks")).json(); render(); }
function render() {
  list.textContent = "";
  for (const task of tasks) {
    if (filter.value === "Open" && task.done) continue;
    const item = document.createElement("li");
    const box = document.createElement("input");
    box.type = "checkbox"; box.checked = task.done; box.setAttribute("aria-label", task.title);
    box.addEventListener("change", async () => {
      await fetch("/api/tasks", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: task.id, done: box.checked }) });
      await load();
    });
    item.append(box, " " + task.title);
    list.append(item);
  }
}
async function addTask() {
  const title = document.getElementById("title").value.trim();
  if (!title) return;
  await fetch("/api/tasks", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ title }) });
  document.getElementById("title").value = "";
  await load();
}
document.getElementById("add").addEventListener("click", addTask);
document.getElementById("title").addEventListener("keydown", (event) => { if (event.key === "Enter") addTask(); });
filter.addEventListener("change", render);
load();
</script></body></html>
"""


def line_of(fragment: str) -> int:
    return next(
        number
        for number, text in enumerate(INDEX_HTML.splitlines(), start=1)
        if fragment in text
    )


FIX_SEARCH = 'if (filter.value === "Open" && task.done) continue;'
FIX_REPLACE = 'if (filter.value === "open" && task.done) continue;'


def action(
    kind: str,
    role: str | None = None,
    name: str | None = None,
    value: str | None = None,
):
    return {
        key: val
        for key, val in {
            "action": kind,
            "role": role,
            "name": name,
            "value": value,
        }.items()
        if val is not None
    }


def add_task(title: str):
    return [
        action("fill", "textbox", "Task", title),
        action("click", "button", "Add task"),
        action("assert_visible", "checkbox", title),
    ]


FAILING_BATCH = [
    *add_task("Trial alpha"),
    action("click", "checkbox", "Trial alpha"),
    action("filter", "combobox", "Filter", "Open"),
    action("assert_hidden", "checkbox", "Trial alpha"),
]
PASSING_BATCH = [
    *add_task("Trial beta"),
    *add_task("Control beta"),
    action("click", "checkbox", "Trial beta"),
    action("filter", "combobox", "Filter", "Open"),
    action("assert_hidden", "checkbox", "Trial beta"),
    action("assert_visible", "checkbox", "Control beta"),
]


class ReplayModel:
    """The recorded turns of the demo. The step follows from the conversation, so a restart agrees."""

    def stream(self, request):
        return self._stream(request)

    async def _stream(self, request):
        from app.ports.agent_model import Finished, ModelUsage, TextDelta
        from app.services.agent.local_runtime import _call

        since = 0
        for message in reversed(request.messages):
            if message.role == "user":
                break
            if message.role == "assistant":
                since += 1
            elif message.role == "tool" and "took too long" in message.text:
                since -= 1  # a check that timed out is asked again, as a person would
        offered = {tool.name for tool in request.tools}
        script = [
            (
                "I'll write the server first.",
                [("create_file", {"path": "server.py", "content": SERVER_PY})],
            ),
            (
                "Now the page.",
                [("create_file", {"path": "public/index.html", "content": INDEX_HTML})],
            ),
            ("Starting the app.", [("start_full_stack_preview", {})]),
            (
                "Checking the Open filter in a browser.",
                [("run_session_browser_actions", {"actions": FAILING_BATCH})],
            ),
            (
                "Before changing anything, I'll trace the filter and record what I find.",
                [
                    (
                        "cite_claim",
                        {
                            "text": "The Open option's value is the lowercase string open",
                            "path": "public/index.html",
                            "start_line": line_of('<option value="open">'),
                            "end_line": line_of('<option value="open">'),
                            "quote": '<option value="open">Open</option>',
                        },
                    ),
                    (
                        "cite_claim",
                        {
                            "text": "The list compares the filter with the capitalised string Open",
                            "path": "public/index.html",
                            "start_line": line_of('filter.value === "Open"'),
                            "end_line": line_of('filter.value === "Open"'),
                            "quote": 'filter.value === "Open"',
                        },
                    ),
                ],
            ),
            (
                "The Open option's value is lowercase but the page compares with `Open`, so nothing is hidden. Fixing the comparison.",
                [
                    (
                        "apply_patch",
                        {
                            "edits": [
                                {
                                    "path": "public/index.html",
                                    "expected_hash": hashlib.sha256(
                                        INDEX_HTML.encode()
                                    ).hexdigest(),
                                    "search": FIX_SEARCH,
                                    "replace": FIX_REPLACE,
                                }
                            ]
                        },
                    )
                ],
            ),
            (
                "Proving the fix with two new tasks.",
                [("run_session_browser_actions", {"actions": PASSING_BATCH})],
            ),
        ]
        # A stack without citations (an older fixture) skips the tracing step.
        if "cite_claim" not in offered:
            script = [step for step in script if step[1][0][0] != "cite_claim"]
        if since < len(script) and script[since][1][0][0] in offered:
            text, calls = script[since]
        else:
            text, calls = (
                "The Open filter now hides completed tasks, and the browser check passes.",
                [],
            )
        requested = [
            _call(f"r{since}{n}", name, **args) for n, (name, args) in enumerate(calls)
        ]
        for start in range(0, len(text), 40):
            yield TextDelta(text[start : start + 40])
            await asyncio.sleep(0.01)
        # A model thinks for a while; the browser answering each card needs that time between turns.
        await asyncio.sleep(THINK_SECONDS)
        for call in requested:
            yield call
        yield Finished(
            "tool_use" if requested else "end_turn",
            ModelUsage(input_tokens=1, output_tokens=1),
        )


def isolate(source: Path, module) -> None:
    code = (
        source.read_text()
        .replace("55433", "56433")
        .replace("codespy-phase2-tests", PROJECT)
    )
    exec(compile(code, str(source), "exec"), module.__dict__)  # noqa: S102


def serve(argv: list[str], replay: bool) -> None:
    """Run the local API: the agent_local server with the Docker sandbox and an admission worker."""
    from app.adapters.queue.memory import MemoryQueue
    from app.adapters.sandbox.devcontainer import DevContainerSandbox
    from app.ports.agent_model import ModelUnavailable
    from app.services.agent.local_runtime import DemoSnapshots
    from app.services.agent.snapshot_files import AdmittedSnapshotFiles

    from scripts import agent_local, phase2_local

    state: dict = {}
    original_app = agent_local.create_app
    seed_demo = agent_local.seed_demo_snapshot

    class Retry:
        """Live Gemini sometimes answers 503 or times out before the first token: ask again."""

        def __init__(self, model):
            self.model = model

        async def stream(self, request):
            for attempt in range(3):
                emitted = False
                try:
                    async for event in self.model.stream(request):
                        emitted = True
                        yield event
                    return
                except ModelUnavailable as error:
                    retryable = error.code in {"model_unavailable", "model_timeout"}
                    if emitted or not retryable or attempt == 2:
                        raise
                    await asyncio.sleep(2 ** (attempt + 1))

    async def seed(*args):
        repository, state["demo"] = await seed_demo(*args)
        return repository, state["demo"]

    class Snapshots(AdmittedSnapshotFiles):
        async def files(self, ref):
            demo = ref.snapshot_id == state.get("demo")
            source = DemoSnapshots().files(ref) if demo else super().files(ref)
            async for entry in source:
                yield entry

    class Reader:
        async def read(self, request):
            data = b"".join(
                [part async for part in state["store"].open_verified(request.archive)]
            )
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                content = archive.read(request.path)
            assert hashlib.sha256(content).hexdigest() == request.sha256
            return content

    build = agent_local.build_local_agent

    def build_with_docker(factory, model=None, **kwargs):
        state["factory"] = factory
        snapshots = Snapshots(factory, Reader())
        state["sandbox"] = DevContainerSandbox(
            Path(os.environ["CODESPY_DEMO_ROOT"]) / "sandbox",
            snapshots,
            image=IMAGE,
            git=True,
            marker=os.environ["CODESPY_DEMO_MARKER"],
            server_dir=ROOT / "work/reh-built-dir",
            server_command=(
                "/opt/vscode-server/bin/code-server-oss",
                "--server-data-dir",
                "/tmp/codespy-demo-server",
            ),
        )
        chosen = ReplayModel() if replay else Retry(model)
        return build(
            factory,
            model=chosen,
            snapshots=snapshots,
            sandbox=state["sandbox"],
            image=IMAGE,
            **kwargs,
        )

    def create_app(settings, ports):
        state["store"] = ports.store
        app = original_app(settings, ports)
        queue = MemoryQueue()
        runner = phase2_local.DockerAdmissionRunner(
            admission_image(), Path(os.environ["CODESPY_DEMO_ROOT"]) / "admission"
        )
        consumer = phase2_local.JobConsumer(
            state["factory"],
            queue,
            phase2_local.JobFinalizer(state["factory"], ports.store),
            phase2_local.StoredAdmissionProcessor(
                state["factory"], ports.store, runner, None
            ),
        )
        runtime = phase2_local.WorkerRuntime(
            phase2_local.OutboxDispatcher(state["factory"], queue), consumer
        )
        state["stop"] = asyncio.Event()

        async def work():
            await runner.qualify()
            await runtime.run(
                state["stop"],
                phase2_local.RecoveryWorker(state["factory"]).tick,
                phase2_local.CleanupWorker(state["factory"], ports.store).tick,
            )

        state["worker"] = asyncio.create_task(work())
        return app

    from app.adapters.sandbox.browser_actions import DockerBrowserActions

    timed = DockerBrowserActions.run

    async def run_timed(self, *args, **kwargs):
        started = time.monotonic()
        try:
            result = await timed(self, *args, **kwargs)
        except BaseException as error:
            print(
                f"browser-actions {time.monotonic() - started:.1f}s {type(error).__name__}",
                flush=True,
            )
            raise
        print(
            f"browser-actions {time.monotonic() - started:.1f}s ok failure={result.get('failure')}",
            flush=True,
        )
        return result

    DockerBrowserActions.run = run_timed
    agent_local.seed_demo_snapshot = seed
    agent_local.build_local_agent = build_with_docker
    agent_local.create_app = create_app
    run = agent_local.run

    async def run_and_clean(args):
        try:
            await run(args)
        finally:
            if "stop" in state:
                state["stop"].set()
                await state["worker"]
            if "sandbox" in state:
                await state["sandbox"].reap()

    agent_local.run = run_and_clean
    sys.argv = [sys.argv[0], *argv]
    agent_local.main()


def admission_image() -> str:
    """The owned admission image id, built once into work/ (no network beyond the package pins)."""
    path = ROOT / "work/demo-admission-image.id"
    if not path.exists():
        subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts/build_admission_image.py"),
                "--image-out",
                str(path),
            ],
            check=True,
            cwd=ROOT,
        )
    text = path.read_text().strip()
    return text if text.startswith("sha256:") else json.loads(text)["image_id"]


def check_commit(output: str, marker: str) -> int:
    """The session's repository holds the person's commit: their name, not the agent's or a placeholder."""
    session = next(
        (
            line.split("=", 1)[1].strip()
            for line in output.splitlines()
            if "COMMITTED_SESSION=" in line
        ),
        "",
    )
    ids = subprocess.check_output(
        ["docker", "ps", "-q", "--filter", f"label=codespy.sandbox.marker={marker}"],
        text=True,
    ).split()
    for container in ids:
        info = subprocess.run(
            [
                "docker",
                "inspect",
                "--format",
                '{{index .Config.Labels "codespy.sandbox.session"}}',
                container,
            ],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        if session and info != session:
            continue
        log = subprocess.run(
            [
                "docker",
                "exec",
                "--workdir",
                "/workspace",
                container,
                "git",
                "log",
                "-2",
                "--format=%an <%ae> | %s",
            ],
            capture_output=True,
            text=True,
            check=False,
        ).stdout
        print("git log in the session container:\n" + log)
        lines = log.strip().splitlines()
        ok = len(lines) == 2 and lines[0].endswith("| Add the task tracker server")
        ok = (
            ok
            and lines[0].startswith("CodeSPY <") is False
            and lines[1].startswith("CodeSPY <")
        )
        return 0 if ok else 1
    print("no session container found")
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--replay", action="store_true", help="the recorded turns, no model call"
    )
    mode.add_argument(
        "--live",
        action="store_true",
        help="Gemini (needs CODESPY_LIVE_GEMINI=1 and a key)",
    )
    parser.add_argument(
        "--drives",
        action="store_true",
        help="the Agent drives variant on a New Project",
    )
    parser.add_argument(
        "--website",
        action="store_true",
        help="live only: New Project, one sentence asks for a minimal website, the agent builds, runs and tests it",
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="the person commits the agent's work from Source Control",
    )
    parser.add_argument(
        "--record", action="store_true", help="keep a video of the browser"
    )
    parser.add_argument(
        "--manual",
        action="store_true",
        help="live only: start the stack and wait so a person can use the IDE; stops when "
        "work/manual-stop exists or on Ctrl-C",
    )
    parser.add_argument("--serve", nargs=argparse.REMAINDER, help=argparse.SUPPRESS)
    args = parser.parse_args()

    guard = types.ModuleType("isolated_guard")
    isolate(ROOT / "backend/app/db/phase2_guard.py", guard)
    phase2_guard.validate_target = guard.validate_target
    isolate(ROOT / "scripts/phase2_db.py", phase2_db)

    if args.serve is not None:
        serve(args.serve, args.replay)
        return 0
    if args.live and (
        os.environ.get("CODESPY_LIVE_GEMINI") != "1"
        or not os.environ.get("GEMINI_API_KEY")
    ):
        raise SystemExit("Live mode needs CODESPY_LIVE_GEMINI=1 and GEMINI_API_KEY.")
    if args.manual and not args.live:
        raise SystemExit("--manual needs --live: a person is asking the real model.")
    if args.website and not args.live:
        raise SystemExit(
            "--website needs --live: the recorded turns do not build a website."
        )
    return run_stack(args)


def run_stack(args) -> int:
    admission_image()  # build before the stack starts
    work = ROOT / "work"
    with tempfile.TemporaryDirectory(prefix=PROJECT, dir=work) as folder:
        directory = Path(folder)
        marker = "codespy-demo-" + uuid.uuid4().hex
        compose = directory / "compose.yaml"
        compose.write_text(
            (ROOT / "compose.phase2-tests.yaml")
            .read_text()
            .replace("55433", "56433")
            .replace("codespy-phase2-tests", PROJECT)
        )
        phase2_db.COMPOSE = compose
        manifest = directory / "owner.env"
        phase2_db.prepare(manifest, services=("postgres",))
        values = phase2_db.read_env(manifest)
        processes: list[subprocess.Popen] = []
        try:
            env = {
                k: v
                for k, v in os.environ.items()
                if not k.startswith(
                    ("AWS_", "GEMINI_", "GOOGLE_API_", "CODESPY_GALLERY_")
                )
            }
            env.update(
                {
                    MODEL_CONTEXT: "local",
                    "CODESPY_GEMINI_BROWSER_REPAIR": "1",
                    "CODESPY_RECORD_DEMO": "1" if args.record else "0",
                    "CODESPY_DEMO_ROOT": str(directory),
                    "CODESPY_DEMO_MARKER": marker,
                }
            )
            api_env = dict(env)
            api_env.update(
                {
                    "AGENT_REACT_STARTER_IMAGE": "codespy-react-starter:local",
                    "AGENT_BROWSER_ACTIONS_IMAGE": "codespy-preview-actions:local",
                    "AGENT_BROWSER_ACTIONS_SECCOMP": str(
                        ROOT / "docker/preview-actions/seccomp.json"
                    ),
                }
            )
            if args.live:
                api_env.update(
                    {
                        k: v
                        for k, v in os.environ.items()
                        if k == "GEMINI_API_KEY" or k.startswith("GEMINI_MODEL_")
                    }
                )
            ids = directory / "ids.env"
            api_log, vite_log = (
                work / "demo-browser-repair-api.log",
                work / "demo-browser-repair-vite.log",
            )
            serve_args = [
                "--env-file",
                str(manifest),
                "--ids-out",
                str(ids),
                "--durable-fixture",
            ]
            serve_args += ["--model", "gemini"] if args.live else []
            mode_flag = "--live" if args.live else "--replay"
            with api_log.open("w") as log:
                processes.append(
                    subprocess.Popen(
                        [sys.executable, __file__, mode_flag, "--serve", *serve_args],
                        env=api_env,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                    )
                )
            with vite_log.open("w") as log:
                processes.append(
                    subprocess.Popen(
                        [
                            "node",
                            "node_modules/vite/bin/vite.js",
                            "--config",
                            "vite.config.vscode.ts",
                            "--port",
                            "5173",
                        ],
                        cwd=ROOT / "frontend",
                        env=env,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                    )
                )
            for _ in range(120):
                if any(p.poll() is not None for p in processes):
                    raise RuntimeError(
                        "a local service stopped; see work/demo-browser-repair-*.log"
                    )
                if (
                    ids.exists()
                    and "Application startup complete" in api_log.read_text()
                    and "Local:" in vite_log.read_text()
                ):
                    break
                time.sleep(1)
            else:
                raise RuntimeError("the local stack did not start")
            found = dict(pair.split("=", 1) for pair in ids.read_text().split())
            if args.manual:
                stop = work / "manual-stop"
                stop.unlink(missing_ok=True)
                (work / "manual-stack.env").write_text(
                    f"REPOSITORY={found['CODESPY_E2E_REPOSITORY']}\n"
                    f"SNAPSHOT={found['CODESPY_E2E_SNAPSHOT']}\n"
                    "URL=http://127.0.0.1:5173/\n"
                )
                print(
                    "stack ready: see work/manual-stack.env; create work/manual-stop to stop"
                )
                sys.stdout.flush()
                while not stop.exists() and all(p.poll() is None for p in processes):
                    time.sleep(2)
                return 0
            env["CODESPY_DEMO_CITES"] = "0" if args.live else "1"
            env.update(
                REPOSITORY=found["CODESPY_E2E_REPOSITORY"],
                SNAPSHOT=found["CODESPY_E2E_SNAPSHOT"],
            )
            spec = (
                "new-project-website.spec.ts"
                if args.website
                else "commit-from-scm.spec.ts"
                if args.commit
                else "new-project-takeover.spec.ts"
                if args.drives
                else "browser-repair-gemini.spec.ts"
            )
            result = subprocess.run(
                [
                    "node",
                    "node_modules/@playwright/test/cli.js",
                    "test",
                    "--config",
                    "playwright.vscode.connected.config.ts",
                    "--output",
                    str(work / "demo-browser-repair-results"),
                    spec,
                ],
                check=False,
                cwd=ROOT / "frontend",
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            print(result.stdout)
            if result.returncode == 0 and args.commit:
                return check_commit(result.stdout, marker)
            return result.returncode
        finally:
            for p in processes:
                p.terminate()
            for p in processes:
                try:
                    p.wait(timeout=25)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
            phase2_db.assert_container(values)
            owned = subprocess.check_output(
                [
                    "docker",
                    "ps",
                    "-aq",
                    "--filter",
                    f"label=codespy.sandbox.marker={marker}",
                ],
                text=True,
            ).split()
            if owned:
                subprocess.run(["docker", "rm", "-f", *owned], check=True)
            phase2_db.compose(values, "down")


if __name__ == "__main__":
    sys.exit(main())
