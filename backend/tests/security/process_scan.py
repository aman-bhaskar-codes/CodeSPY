# ruff: noqa: E501
"""Finds every place a module can start a process (SEC-2): imports and calls, by their real names."""

import ast
from dataclasses import dataclass

FORBIDDEN_MODULES = {"subprocess", "pty"}
#: (module, attribute) pairs that start or replace a process.
FORBIDDEN_CALLS = {
    ("os", "system"),
    ("os", "popen"),
    ("os", "fork"),
    ("os", "forkpty"),
    ("os", "posix_spawn"),
    ("os", "posix_spawnp"),
    ("asyncio", "create_subprocess_exec"),
    ("asyncio", "create_subprocess_shell"),
    ("pty", "spawn"),
    ("pty", "fork"),
}
FORBIDDEN_OS_PREFIXES = ("spawn", "exec")  # os.spawnl, os.execv, ...
LOOP_METHODS = {"subprocess_exec", "subprocess_shell"}
DYNAMIC_IMPORTERS = {"__import__", "import_module"}


@dataclass(frozen=True)
class Finding:
    line: int
    what: str


def _forbidden_attr(module: str, attr: str) -> bool:
    if (module, attr) in FORBIDDEN_CALLS:
        return True
    return module == "os" and attr.startswith(FORBIDDEN_OS_PREFIXES)


def scan_source(source: str) -> list[Finding]:
    tree = ast.parse(source)
    found: list[Finding] = []
    aliases: dict[str, str] = {}  # local name -> module it stands for
    imported: dict[str, tuple[str, str]] = {}  # local name -> (module, attribute)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for item in node.names:
                root = item.name.split(".")[0]
                aliases[item.asname or root] = item.name if item.asname else root
                if root in FORBIDDEN_MODULES:
                    found.append(Finding(node.lineno, f"imports {item.name}"))
        elif isinstance(node, ast.ImportFrom) and node.module:
            root = node.module.split(".")[0]
            if root in FORBIDDEN_MODULES:
                found.append(Finding(node.lineno, f"imports from {node.module}"))
            for item in node.names:
                imported[item.asname or item.name] = (node.module, item.name)
                if _forbidden_attr(node.module, item.name):
                    found.append(Finding(node.lineno, f"imports {node.module}.{item.name}"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute):
            if func.attr in LOOP_METHODS:
                found.append(Finding(node.lineno, f"calls .{func.attr}"))
            if isinstance(func.value, ast.Name):
                module = aliases.get(func.value.id)
                if module is not None and (
                    module.split(".")[0] in FORBIDDEN_MODULES or _forbidden_attr(module, func.attr)
                ):
                    found.append(Finding(node.lineno, f"calls {module}.{func.attr}"))
        elif isinstance(func, ast.Name):
            pair = imported.get(func.id)
            if pair is not None and (
                pair[0].split(".")[0] in FORBIDDEN_MODULES or _forbidden_attr(*pair)
            ):
                found.append(Finding(node.lineno, f"calls {pair[0]}.{pair[1]}"))
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
        if name in DYNAMIC_IMPORTERS and node.args:
            arg = node.args[0]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                if arg.value.split(".")[0] in FORBIDDEN_MODULES:
                    found.append(Finding(node.lineno, f"imports {arg.value} dynamically"))
            else:
                found.append(Finding(node.lineno, "imports a module by a computed name"))
    return found
