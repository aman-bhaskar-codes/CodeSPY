"""Start the static preview selected by the workspace owner."""

from app.contracts.agent_tools import AgentToolArgs, AgentToolResultV1
from app.services.agent.tools.base import ToolContext, fail, succeed
from app.services.agent.tools.exec_tools import ExecPlan, ExecTool, execute

BUILD_PREVIEW_PREFIX = "/build-preview "
START_PREVIEW = """
import http.client
import socket
import subprocess
import sys
import time
from pathlib import Path

root = Path.cwd() / "public"
if root.is_symlink() or not (root / "index.html").is_file():
    sys.exit("Create public/index.html before starting the preview.")
with socket.socket() as probe:
    if probe.connect_ex(("127.0.0.1", 3000)) == 0:
        sys.exit("Port 3000 is already in use.")
server = subprocess.Popen(
    [sys.executable, "-I", "-m", "http.server", "3000", "--bind", "127.0.0.1",
     "--directory", str(root)],
    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    start_new_session=True,
)
ready = False
try:
    for _ in range(40):
        if server.poll() is not None:
            break
        connection = http.client.HTTPConnection("127.0.0.1", 3000, timeout=0.25)
        try:
            connection.request("GET", "/")
            ready = connection.getresponse().status == 200 and server.poll() is None
        except OSError:
            pass
        finally:
            connection.close()
        if ready:
            print(f"Serving public/ on port 3000 (PID {server.pid})", flush=True)
            break
        time.sleep(0.1)
finally:
    if not ready and server.poll() is None:
        server.kill()
        server.wait()
if not ready:
    sys.exit("The preview server did not start.")
"""


class StartStaticPreview(ExecTool):
    name = "start_static_preview"
    description = (
        "Start the approved, session-local static server for public/index.html on port 3000."
    )
    source = "workspace_preview"
    args_model = AgentToolArgs

    async def prepare(self, ctx: ToolContext, args: AgentToolArgs) -> ExecPlan:
        return ExecPlan(
            argv=("python3", "-I", "-c", START_PREVIEW),
            cwd=".",
            timeout_s=20,
            env={},
            shell=False,
            risk="medium",
            display="Start Python static server for public/ on 127.0.0.1:3000",
            rule_key="start_static_preview",
        )

    async def run_plan(self, ctx: ToolContext, plan: ExecPlan) -> AgentToolResultV1:
        outcome = await execute(ctx, plan)
        if outcome.exit_code != 0:
            return fail(
                "unavailable",
                "preview_start_failed",
                outcome.stderr.strip() or "Preview failed to start.",
            )
        return succeed(
            outcome.stdout.strip(),
            summary="Live preview ready on port 3000",
            data={"duration_ms": outcome.duration_ms},
        )


REACT_PREVIEW_PREFIX = "/build-react "
FULL_STACK_PREVIEW_PREFIX = "/build-full-stack "
FULL_STACK_FRONTEND = """
from http.client import HTTPConnection
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

class Frontend(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory="public", **kwargs)

    def list_directory(self, path):
        self.send_error(404)

    def send_head(self):
        path = Path(self.translate_path(self.path)).resolve()
        if not path.is_relative_to(Path("public").resolve()):
            self.send_error(404)
            return None
        return super().send_head()

    def do_GET(self):
        if urlsplit(self.path).path.startswith("/api/"):
            self.forward()
        else:
            super().do_GET()

    def do_POST(self):
        if urlsplit(self.path).path.startswith("/api/"):
            self.forward()
        else:
            self.send_error(404)

    def forward(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 <= length <= 65536:
                self.send_error(413)
                return
        except ValueError:
            self.send_error(400)
            return
        if self.headers.get("Transfer-Encoding"):
            self.send_error(400)
            return
        target = urlsplit(self.path)
        if target.scheme or target.netloc or not target.path.startswith("/api/"):
            self.send_error(400)
            return
        upstream = HTTPConnection("127.0.0.1", 8001, timeout=5)
        try:
            upstream.request(self.command, self.path, self.rfile.read(length), {
                "Content-Type": self.headers.get("Content-Type", "application/json"),
            })
            response = upstream.getresponse()
            data = response.read(1048577)
            if len(data) > 1048576:
                self.send_error(502)
                return
            self.send_response(response.status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
        except OSError:
            self.send_error(502)
        finally:
            upstream.close()

ThreadingHTTPServer(("127.0.0.1", 3000), Frontend).serve_forever()
"""
FULL_STACK_BACKEND = """
import signal
import subprocess
import sys
import time
from pathlib import Path

source = Path("server.py")
child = None
stopping = False

def stop(*_):
    global stopping
    stopping = True

def stop_child():
    if child is not None and child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=2)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()

signal.signal(signal.SIGTERM, stop)
signal.signal(signal.SIGINT, stop)
revision = None
try:
    while not stopping:
        current = source.read_bytes() if source.is_file() and not source.is_symlink() else None
        if current != revision:
            stop_child()
            revision = current
            if revision is not None:
                child = subprocess.Popen([sys.executable, "-I", str(source)])
        time.sleep(0.25)
finally:
    stop_child()
"""
START_FULL_STACK = """
import http.client
import socket
import subprocess
import sys
import time
from pathlib import Path

for name in ("public", "public/index.html", "server.py"):
    if Path(name).is_symlink():
        sys.exit("Preview entry points must not be symlinks.")
if not Path("public/index.html").is_file() or not Path("server.py").is_file():
    sys.exit("Create public/index.html and server.py before starting the preview.")
for port in (3000, 8001):
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            sys.exit(f"Port {port} is already in use.")

def launch(*argv):
    return subprocess.Popen(
        [sys.executable, "-I", *argv], stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )

def ready(process, port, path):
    until = time.monotonic() + 5
    while time.monotonic() < until and process.poll() is None:
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=0.3)
        try:
            connection.request("GET", path)
            if connection.getresponse().status == 200 and process.poll() is None:
                return True
        except OSError:
            pass
        finally:
            connection.close()
        time.sleep(0.1)
    return False

processes = []
success = False
try:
    backend = launch("-c", sys.argv[2])
    processes.append(backend)
    if not ready(backend, 8001, "/api/health"):
        sys.exit("Backend did not answer GET /api/health on port 8001.")
    frontend = launch("-c", sys.argv[1])
    processes.append(frontend)
    if not ready(frontend, 3000, "/") or not ready(frontend, 3000, "/api/health"):
        sys.exit("Frontend or its API bridge did not become ready on port 3000.")
    print(f"Backend ready on port 8001 (PID {backend.pid})", flush=True)
    print(f"Frontend ready on port 3000 (PID {frontend.pid})", flush=True)
    success = True
finally:
    if not success:
        for process in reversed(processes):
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
            process.wait()
"""


class StartFullStackPreview(StartStaticPreview):
    name = "start_full_stack_preview"
    description = (
        "Start server.py and the frontend, verify their health, then open the IDE preview."
    )

    async def prepare(self, ctx: ToolContext, args: AgentToolArgs) -> ExecPlan:
        return ExecPlan(
            argv=("python3", "-I", "-c", START_FULL_STACK, FULL_STACK_FRONTEND, FULL_STACK_BACKEND),
            cwd=".",
            timeout_s=25,
            env={},
            shell=False,
            risk="medium",
            display="Start server.py on port 8001 and frontend on port 3000",
            rule_key=self.name,
        )
