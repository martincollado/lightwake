# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-038 static guard. The effective role in a project (workspace role capped by the project
role) only counts if the write path asks for it: `get_project(..., need=Role.EDITOR)`. A service
that calls `actor.write()` and then resolves the project with the default `need` would let a project
viewer (a workspace editor) write. The walk tests find that through the API and the MCP; this finds
it in the code, including in the helpers a service calls (`_shot`, `_row`, `get_canvas`, `_load`...).
"""

import ast
from pathlib import Path

import lightwake_domain

ROOT = Path(lightwake_domain.__file__).parent
SOURCES = [*ROOT.glob("services/*.py"), *ROOT.glob("assistant/*.py"), ROOT / "exchange.py"]


def _functions(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            yield node


def _call_name(call: ast.Call) -> str | None:
    f = call.func
    return f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None


def _own_calls(fn: ast.AST):
    """Calls of this function only, not of the functions nested in it."""
    stack = list(ast.iter_child_nodes(fn))
    while stack:
        node = stack.pop()
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            continue
        if isinstance(node, ast.Call):
            yield node
        stack.extend(ast.iter_child_nodes(node))


class _Resolver:
    """A function that resolves or checks a project for its caller and takes a `need`."""

    def __init__(self, fn: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        args = [*fn.args.posonlyargs, *fn.args.args]
        self.position = next((i for i, a in enumerate(args) if a.arg == "need"), None)
        defaults = [None] * (len(args) - len(fn.args.defaults)) + list(fn.args.defaults)
        default = defaults[self.position] if self.position is not None else None
        kwonly = {a.arg: d for a, d in zip(fn.args.kwonlyargs, fn.args.kw_defaults, strict=True)}
        if self.position is None:
            default = kwonly.get("need")
        # a helper that defaults to EDITOR needs no argument from a writer
        self.default_is_editor = isinstance(default, ast.Attribute) and default.attr == "EDITOR"

    def satisfied_by(self, call: ast.Call) -> bool:
        if self.default_is_editor or any(k.arg == "need" for k in call.keywords):
            return True
        return self.position is not None and len(call.args) > self.position


def _resolvers_of(tree: ast.AST) -> dict[str, _Resolver]:
    """What a module may call to resolve a project: the shared ones (`get_project`,
    `require_project`, `require_row`) and its own helpers that take a `need`."""
    shared: dict[str, _Resolver] = {}
    for path in (ROOT / "services/common.py", ROOT / "services/access.py"):
        for fn in _functions(ast.parse(path.read_text())):
            if fn.name in ("get_project", "require_project", "require_row"):
                shared[fn.name] = _Resolver(fn)
    own = {
        fn.name: _Resolver(fn)
        for fn in _functions(tree)
        if any(a.arg == "need" for a in [*fn.args.args, *fn.args.kwonlyargs])
    }
    return {**shared, **own}


def test_every_write_resolves_its_project_with_the_effective_role():
    missing = []
    checked = 0
    helpers_seen: set[str] = set()
    for path in SOURCES:
        tree = ast.parse(path.read_text())
        resolvers = _resolvers_of(tree)
        helpers_seen |= set(resolvers)
        for fn in _functions(tree):
            calls = list(_own_calls(fn))
            writes = any(
                isinstance(c.func, ast.Attribute)
                and c.func.attr == "write"
                and isinstance(c.func.value, ast.Name)
                and c.func.value.id == "actor"
                for c in calls
            )
            if not writes:
                continue
            for c in calls:
                name = _call_name(c)
                if name in resolvers and name != fn.name:
                    checked += 1
                    if not resolvers[name].satisfied_by(c):
                        missing.append(f"{path.relative_to(ROOT)}:{c.lineno} {fn.name} -> {name}")
    assert {"get_project", "get_canvas", "_row", "_shot", "_load"} <= helpers_seen
    assert checked >= 90, checked  # the guard really looked at the write paths
    assert not missing, "a write resolves its project without `need`:\n" + "\n".join(missing)
