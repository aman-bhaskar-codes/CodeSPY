"""The security inventory (SEC-0): what the backend exposes and where it touches the database, processes, models and files.

Usage:
    python scripts/security_inventory.py            write work/security-inventory.json
    python scripts/security_inventory.py --check    fail when something is not in the reviewed baseline
    python scripts/security_inventory.py --update   rewrite the baseline (after a review)

The baseline is ``backend/tests/security/inventory_baseline.json``. A new route, a new SQL statement built from
anything but a constant, a new process site or a new model-call site fails ``--check`` until it is reviewed and
added with ``--update``; the diff of the baseline is what the reviewer reads.
"""

import argparse
import ast
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "backend" / "app"
BASELINE = ROOT / "backend" / "tests" / "security" / "inventory_baseline.json"
OUT = ROOT / "work" / "security-inventory.json"

sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "tests" / "security"))

MODEL_CALLS = {
    "stream",
    "execute_call",
    "embed",
    "generate_content",
    "converse",
    "converse_stream",
}
MODEL_RECEIVERS = {"model", "gateway", "embedder", "_model", "_gateway"}
#: Methods that only a model client has, whatever the receiver is called.
MODEL_ONLY_CALLS = {"converse", "converse_stream", "generate_content", "invoke_model"}
REDACTION_NAMES = {
    "redact",
    "redact_text",
    "apply_privacy_transform",
    "privacy_transform",
}
FILE_CALLS = {
    "open",
    "read_bytes",
    "write_bytes",
    "read_text",
    "write_text",
    "unlink",
    "rmtree",
}


#: Reviewed statements built from something other than a fixed string: (file, start of the code) -> why it is safe.
SQL_VERDICTS = {
    ("backend/app/repositories/accounting_repository.py", "statements[name]"): (
        "a dictionary of four fixed statements, looked up by a name the code chooses"
    ),
    (
        "backend/app/services/agent/control.py",
        "f\"interval '{int(self.lease_seconds)}",
    ): ("the only value is an integer made by int() from a constructor argument"),
    ("backend/app/services/embed_job.py", "statement"): (
        "the loop variable runs over a tuple of fixed statements"
    ),
    ("backend/app/services/publication.py", 'f"SET LOCAL statement_timeout'): (
        "an integer from settings, checked to be 1 to 20 in the constructor and converted with int()"
    ),
    ("backend/app/services/publication.py", 'f"SET LOCAL idle_in_transaction'): (
        "an integer from settings, checked to be 1 to 90 in the constructor and converted with int()"
    ),
}


def verdict(path: str, snippet: str) -> str | None:
    for (file, start), why in SQL_VERDICTS.items():
        if path == file.removeprefix("backend/") and snippet.startswith(start):
            return why
    return None


def modules() -> list[Path]:
    return sorted(p for p in APP.rglob("*.py") if "__pycache__" not in p.parts)


def rel(path: Path) -> str:
    return path.relative_to(ROOT / "backend").as_posix()


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def imports_sqlalchemy_text(tree: ast.AST) -> bool:
    """Only ``text`` taken from SQLAlchemy is SQL (the analyzers have their own ``text`` for syntax nodes)."""
    return any(
        isinstance(n, ast.ImportFrom)
        and (n.module or "").split(".")[0] == "sqlalchemy"
        and any(a.name == "text" and a.asname is None for a in n.names)
        for n in ast.walk(tree)
    )


def _is_constant_sql(node: ast.AST, constants: set[str]) -> bool:
    """A string that is fixed in the source: a literal, implicit concatenation, or a module constant."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return True
    if isinstance(node, ast.JoinedStr):
        return not any(isinstance(v, ast.FormattedValue) for v in node.values)
    if isinstance(node, ast.Name):
        return node.id in constants
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _is_constant_sql(node.left, constants) and _is_constant_sql(
            node.right, constants
        )
    return False


def _module_constants(tree: ast.Module) -> set[str]:
    out: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Assign) and _is_constant_sql(node.value, out):
            out.update(t.id for t in node.targets if isinstance(t, ast.Name))
    return out


def sql_sites(
    tree: ast.AST, source: str, path: str
) -> tuple[int, list[dict[str, object]]]:
    """Every ``text(...)`` call: how many are fixed strings, and each one that is not.

    A thin wrapper such as ``_rows(session, query, **params)`` that calls ``text(query)`` is cleared when every
    call to the wrapper in the module passes a fixed string; a call that does not is reported at its own line.
    """
    if not imports_sqlalchemy_text(tree) or not isinstance(tree, ast.Module):
        return 0, []
    constants = _module_constants(tree)
    constant = 0
    other: list[dict[str, object]] = []
    wrappers: dict[
        str, int
    ] = {}  # function name -> index of the parameter passed to text()
    in_wrapper: set[int] = set()  # the text() calls inside those functions
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        params = [a.arg for a in fn.args.args]
        for node in ast.walk(fn):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "text"
                and node.args
                and isinstance(node.args[0], ast.Name)
                and node.args[0].id in params
            ):
                wrappers[fn.name] = params.index(node.args[0].id)
                in_wrapper.add(id(node))
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "text"
            and node.args
        ):
            continue
        arg = node.args[0]
        if _is_constant_sql(arg, constants) or id(node) in in_wrapper:
            constant += 1  # a wrapper's own text(): its callers are checked below
            continue
        kind = "fstring" if isinstance(arg, ast.JoinedStr) else "expression"
        snippet = " ".join((ast.get_source_segment(source, arg) or "").split())
        other.append(
            {
                "file": path,
                "kind": kind,
                "id": digest(f"{path}:{snippet}"),
                "snippet": snippet[:160],
                "verdict": verdict(path, snippet),
            }
        )
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in wrappers
        ):
            index = wrappers[node.func.id]
            given = node.args[index] if index < len(node.args) else None
            if given is None:
                given = next(
                    (
                        k.value
                        for k in node.keywords
                        if k.arg == "query" or k.arg == "statement"
                    ),
                    None,
                )
            if given is not None and not _is_constant_sql(given, constants):
                snippet = " ".join(
                    (ast.get_source_segment(source, given) or "").split()
                )
                other.append(
                    {
                        "file": path,
                        "kind": f"call to {node.func.id}",
                        "id": digest(f"{path}:{node.func.id}:{snippet}"),
                        "snippet": snippet[:160],
                        "verdict": None,
                    }
                )
    return constant, other


def model_sites(tree: ast.AST, path: str) -> list[dict[str, object]]:
    found: list[dict[str, object]] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in MODEL_CALLS
        ):
            value = node.func.value
            name = (
                value.attr
                if isinstance(value, ast.Attribute)
                else getattr(value, "id", "")
            )
            if name in MODEL_RECEIVERS or node.func.attr in MODEL_ONLY_CALLS:
                found.append({"file": path, "call": f"{name}.{node.func.attr}"})
    return found


def redaction_in(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in REDACTION_NAMES:
            return True
        if isinstance(node, ast.ImportFrom) and any(
            a.name in REDACTION_NAMES for a in node.names
        ):
            return True
        if isinstance(node, ast.ImportFrom) and (node.module or "").endswith(
            "privacy_transform"
        ):
            return True
    return False


def file_sites(tree: ast.AST) -> int:
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
            if name in FILE_CALLS:
                count += 1
    return count


def build() -> dict[str, object]:
    from app.security.capabilities import ROUTE_CAPABILITIES, Access
    from process_scan import scan_source

    routes = []
    for (method, path), cap in sorted(
        ROUTE_CAPABILITIES.items(), key=lambda kv: (kv[0][1], kv[0][0])
    ):
        mutation = method in {"POST", "PUT", "DELETE", "PATCH"}
        routes.append(
            {
                "method": method,
                "path": path,
                "capability": str(
                    cap.value
                    if isinstance(cap, Access) or hasattr(cap, "value")
                    else cap
                ),
                "mutation": mutation,
                # The boundary middleware demands session, origin and CSRF on every mutation but the webhook,
                # which is authenticated by its signature instead.
                "mutation_guard": (
                    "signature"
                    if path == "/api/v1/webhooks/github"
                    else "session+origin+csrf"
                )
                if mutation and method != "WS"
                else None,
            }
        )
    sql_constant = 0
    sql_other: list[dict[str, object]] = []
    processes: list[dict[str, object]] = []
    models: list[dict[str, object]] = []
    files: dict[str, int] = {}
    redacting: list[str] = []
    for module in modules():
        source = module.read_text()
        tree = ast.parse(source)
        path = rel(module)
        c, o = sql_sites(tree, source, path)
        sql_constant += c
        sql_other.extend(o)
        for f in scan_source(source):
            processes.append({"file": path, "what": f.what})
        sites = model_sites(tree, path)
        models.extend(sites)
        if sites and redaction_in(tree):
            redacting.append(path)
        n = file_sites(tree)
        if n:
            files[path] = n
    unique_processes = sorted({(p["file"], p["what"]) for p in processes})
    unique_models = sorted({(m["file"], m["call"]) for m in models})
    return {
        "routes": routes,
        "sql": {
            "constant_sites": sql_constant,
            "non_constant_sites": sorted(
                sql_other, key=lambda s: (str(s["file"]), str(s["id"]))
            ),
        },
        "process_sites": [{"file": f, "what": w} for f, w in unique_processes],
        "model_call_sites": [
            {"file": f, "call": c, "redaction_in_module": f in redacting}
            for f, c in unique_models
        ],
        "file_access_modules": dict(sorted(files.items())),
    }


def keys(inventory: dict[str, object]) -> dict[str, set[str]]:
    routes = inventory["routes"]
    sql = inventory["sql"]
    assert isinstance(routes, list) and isinstance(sql, dict)
    return {
        "routes": {f"{r['method']} {r['path']}" for r in routes},
        "sql": {f"{s['file']}#{s['id']}" for s in sql["non_constant_sites"]},
        "processes": {f"{p['file']}: {p['what']}" for p in inventory["process_sites"]},  # type: ignore[attr-defined]
        "models": {f"{m['file']}: {m['call']}" for m in inventory["model_call_sites"]},  # type: ignore[attr-defined]
        "files": set(inventory["file_access_modules"]),  # type: ignore[arg-type]
    }


def check() -> int:
    current = keys(build())
    if not BASELINE.exists():
        print("no baseline: run with --update after a review", file=sys.stderr)
        return 1
    reviewed = keys(json.loads(BASELINE.read_text()))
    bad = False
    for site in build()["sql"]["non_constant_sites"]:  # type: ignore[index]
        if site["verdict"] is None:
            print(
                f"SQL WITHOUT A REVIEW VERDICT: {site['file']}: {site['snippet']}",
                file=sys.stderr,
            )
            bad = True
    for name in current:
        new = sorted(current[name] - reviewed[name])
        gone = sorted(reviewed[name] - current[name])
        for item in new:
            print(f"NOT REVIEWED ({name}): {item}", file=sys.stderr)
            bad = True
        for item in gone:
            print(
                f"GONE ({name}): {item}  (run --update so the baseline stays exact)",
                file=sys.stderr,
            )
            bad = True
    if bad:
        print("security inventory differs from the reviewed baseline", file=sys.stderr)
        return 1
    print("security inventory matches the reviewed baseline")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--update", action="store_true")
    args = parser.parse_args()
    if args.check:
        return check()
    inventory = build()
    target = BASELINE if args.update else OUT
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(inventory, indent=2, sort_keys=True) + "\n")
    print(f"wrote {target.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
