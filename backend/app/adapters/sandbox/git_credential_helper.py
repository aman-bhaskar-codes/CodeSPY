# ruff: noqa: E501
"""Git's credential helper for a dev container (GH-2), and the relay that lets it ask the host. Standard library only: it is mounted into the container
and run there with ``python3``.

    credential.helper = !python3 /opt/codespy/git_credential_helper.py        (git runs it as ``... get`` with the request on stdin)
    python3 git_credential_helper.py --serve                                  (the relay: started by the host with ``docker exec -i``)

``get`` (git needs a password) sends the host and repository path to the relay's socket and prints back what the host answers, ``username=`` and
``password=``, for git to use once. ``store`` and ``erase`` do nothing: nothing is remembered, so no token is ever written by git. The relay is one process
in the container: it listens on a Unix socket in the container's own tmpfs and passes each request, as one JSON line, to the host on its standard output, and
the host's answer back from its standard input. The token therefore lives only in these pipes, in this process's memory and in git's for the length of one
request: never in a file, an environment variable or a command line. Only ``https`` requests for ``github.com`` are forwarded; the host decides everything else.
"""

import contextlib
import json
import os
import socket
import sys
import threading

SOCKET = os.environ.get("CODESPY_CRED_SOCKET", "/tmp/.cs-cred.sock")  # noqa: S108 - the container's own tmpfs
FORWARDED_HOSTS = {"github.com"}
MAX_LINE = 65536


def _read_fields(stream) -> dict[str, str]:  # type: ignore[no-untyped-def]
    fields: dict[str, str] = {}
    for line in stream:
        line = line.rstrip("\n")
        if not line:
            break
        key, _, value = line.partition("=")
        fields[key] = value
    return fields


def _ask(request: dict[str, str]) -> dict[str, str]:
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(30)
        client.connect(SOCKET)
        client.sendall((json.dumps(request) + "\n").encode())
        data = b""
        while not data.endswith(b"\n") and len(data) < MAX_LINE:
            chunk = client.recv(4096)
            if not chunk:
                break
            data += chunk
    answer: dict[str, str] = json.loads(data or b"{}")
    return answer


def get() -> int:
    fields = _read_fields(sys.stdin)
    if fields.get("protocol") != "https" or fields.get("host") not in FORWARDED_HOSTS:
        return 0  # not ours: print nothing, git moves on
    try:
        answer = _ask({"op": "get", "host": fields["host"], "path": fields.get("path", "")})
    except (OSError, ValueError):
        return 1
    if "password" not in answer:
        return 1
    sys.stdout.write(
        f"username={answer.get('username', 'x-access-token')}\npassword={answer['password']}\n"
    )
    return 0


def serve() -> int:
    """The relay: sockets in, JSON lines out to the host, answers back by id."""
    with contextlib.suppress(OSError):
        os.unlink(SOCKET)
    server = socket.socket(socket.AF_UNIX)
    server.bind(SOCKET)
    os.chmod(SOCKET, 0o600)
    server.listen(8)
    waiting: dict[int, tuple[threading.Event, list[dict[str, str]]]] = {}
    lock = threading.Lock()
    counter = [0]

    def answers() -> None:
        for line in sys.stdin:
            try:
                message = json.loads(line)
                with lock:
                    event, slot = waiting.pop(int(message["id"]))
                slot.append(message.get("reply") or {})
                event.set()
            except (ValueError, KeyError, TypeError):
                continue
        os._exit(0)  # the host closed the pipe: the session is over

    threading.Thread(target=answers, daemon=True).start()

    def handle(conn: socket.socket) -> None:
        with conn:
            conn.settimeout(30)
            data = b""
            while not data.endswith(b"\n") and len(data) < MAX_LINE:
                chunk = conn.recv(4096)
                if not chunk:
                    return
                data += chunk
            try:
                request = json.loads(data)
            except ValueError:
                return
            event = threading.Event()
            slot: list[dict[str, str]] = []
            with lock:
                counter[0] += 1
                number = counter[0]
                waiting[number] = (event, slot)
                sys.stdout.write(json.dumps({"id": number, "request": request}) + "\n")
                sys.stdout.flush()
            reply = slot[0] if event.wait(25) and slot else {"error": "no_answer"}
            conn.sendall((json.dumps(reply) + "\n").encode())

    while True:
        connection, _ = server.accept()
        threading.Thread(target=handle, args=(connection,), daemon=True).start()


def main(argv: list[str]) -> int:
    if argv[1:2] == ["--serve"]:
        return serve()
    if argv[1:2] == ["get"]:
        return get()
    sys.stdin.read()  # store and erase: forget it
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
