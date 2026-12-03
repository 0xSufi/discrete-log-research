"""Static policy for generic-group candidates: they must only use the counting oracle.

Operation counts are only meaningful if a solver cannot do group arithmetic behind the oracle's
back.  The oracle keeps ``p`` in a closure; this check forbids the introspection routes to it
(underscore attributes, ``getattr``/``vars``/``globals``, imports beyond a small allow-list).
It is a policy, not a proof of isolation: wall time is reported alongside operation counts.
"""
from __future__ import annotations

import ast

ALLOWED_IMPORTS = {"math", "random", "itertools", "collections", "heapq", "functools", "bisect", "array"}
FORBIDDEN_NAMES = {
    "eval", "exec", "compile", "getattr", "setattr", "delattr", "vars", "globals", "locals",
    "open", "__import__", "type", "object", "super", "memoryview", "breakpoint", "input", "help",
}


def check_generic_source(source: str) -> list[str]:
    problems: list[str] = []
    try:
        tree = ast.parse(source)
    except SyntaxError as error:
        return [f"syntax error: {error}"]
    if not any(isinstance(node, ast.FunctionDef) and node.name == "solve" for node in tree.body):
        problems.append("no top-level solve(G, g, h)")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] not in ALLOWED_IMPORTS:
                    problems.append(f"import of {alias.name} is not allowed")
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] not in ALLOWED_IMPORTS:
                problems.append(f"import from {node.module} is not allowed")
        elif isinstance(node, ast.Attribute) and node.attr.startswith("_"):
            problems.append(f"access to private attribute .{node.attr}")
        elif isinstance(node, ast.Name) and (node.id in FORBIDDEN_NAMES or node.id.startswith("__")):
            problems.append(f"use of {node.id} is not allowed")
    return sorted(set(problems))
