# -*- coding: utf-8 -*-
"""
Reject unmanaged filesystem writes in non-core app backends.

Apps must mutate the disk via ``self.cleep_filesystem`` (scoped to APP_*).
Raw ``open(..., "w")``, ``os.remove``, ``shutil.*``, ``Path.write_*``, etc.
in ``backend/`` are rejected.

Core modules (``CORE_MODULES``) are skipped.
Tests / scripts are not scanned (backend only).

Suppress a single line with:  # noqa: unmanaged-fs
"""

from __future__ import annotations

import ast
import os

try:
    from cleep.common import CORE_MODULES
except ImportError:  # pragma: no cover - developer/CI hosts without cleep
    CORE_MODULES = [
        "system",
        "update",
        "audio",
        "network",
        "cleepbus",
        "parameters",
    ]

NOQA_TOKEN = "noqa: unmanaged-fs"

FORBIDDEN_OS = frozenset(
    {
        "remove",
        "unlink",
        "makedirs",
        "mkdir",
        "rename",
        "renames",
        "replace",
        "rmdir",
        "removedirs",
    }
)

FORBIDDEN_SHUTIL = frozenset(
    {
        "copy",
        "copy2",
        "copyfile",
        "copyfileobj",
        "copytree",
        "move",
        "rmtree",
        "copymode",
        "copystat",
    }
)

FORBIDDEN_PATH_METHODS = frozenset(
    {
        "write_text",
        "write_bytes",
        "touch",
        "mkdir",
        "unlink",
        "rmdir",
        "rename",
        "replace",
        "chmod",
        "symlink_to",
        "hardlink_to",
    }
)


def is_core_module(module_name: str) -> bool:
    return module_name.strip().lower() in [m.lower() for m in CORE_MODULES]


def _is_write_mode(mode_node: ast.AST | None) -> bool:
    """Return True if open mode clearly allows writing."""
    if mode_node is None:
        return False
    if isinstance(mode_node, ast.Constant) and isinstance(mode_node.value, str):
        mode = mode_node.value
        return any(c in mode for c in ("w", "a", "x", "+"))
    # Non-constant mode: treat as potentially writing
    return True


def _call_name(node: ast.Call) -> tuple[str | None, str | None]:
    """Return (module_or_none, func_name) for simple calls."""
    func = node.func
    if isinstance(func, ast.Name):
        return None, func.id
    if isinstance(func, ast.Attribute):
        if isinstance(func.value, ast.Name):
            return func.value.id, func.attr
        return None, func.attr
    return None, None


def _is_cleep_filesystem_call(node: ast.Call) -> bool:
    """True for self.cleep_filesystem.* or cleep_filesystem.*."""
    func = node.func
    if not isinstance(func, ast.Attribute):
        return False
    value = func.value
    if isinstance(value, ast.Attribute) and value.attr == "cleep_filesystem":
        return True
    if isinstance(value, ast.Name) and value.id == "cleep_filesystem":
        return True
    return False


def _line_has_noqa(source_lines: list[str], lineno: int) -> bool:
    if lineno < 1 or lineno > len(source_lines):
        return False
    return NOQA_TOKEN in source_lines[lineno - 1]


class UnmanagedFilesystemVisitor(ast.NodeVisitor):
    def __init__(self, filename: str, source_lines: list[str]):
        self.filename = filename
        self.source_lines = source_lines
        self.hits: list[tuple[int, str]] = []

    def _report(self, node: ast.AST, message: str) -> None:
        lineno = getattr(node, "lineno", 1)
        if _line_has_noqa(self.source_lines, lineno):
            return
        self.hits.append((lineno, message))

    def visit_Call(self, node: ast.Call) -> None:
        if _is_cleep_filesystem_call(node):
            self.generic_visit(node)
            return

        mod, name = _call_name(node)
        if name is None:
            self.generic_visit(node)
            return

        if name == "open" and mod in (None, "io"):
            mode = None
            if len(node.args) >= 2:
                mode = node.args[1]
            for kw in node.keywords or ():
                if kw.arg == "mode":
                    mode = kw.value
            if _is_write_mode(mode):
                self._report(
                    node,
                    "unmanaged filesystem access: %s.open() with write mode " "(use self.cleep_filesystem)" % (mod or "builtin"),
                )
            self.generic_visit(node)
            return

        if mod == "os" and name in FORBIDDEN_OS:
            self._report(
                node,
                "unmanaged filesystem access: os.%s() (use self.cleep_filesystem)" % name,
            )
        elif mod == "shutil" and name in FORBIDDEN_SHUTIL:
            self._report(
                node,
                "unmanaged filesystem access: shutil.%s() " "(use self.cleep_filesystem)" % name,
            )
        elif mod is None and name in FORBIDDEN_PATH_METHODS:
            self._report(
                node,
                "unmanaged filesystem access: Path.%s() " "(use self.cleep_filesystem)" % name,
            )
        elif (
            isinstance(node.func, ast.Attribute)
            and node.func.attr == "open"
            and _is_write_mode(
                node.args[1]
                if len(node.args) >= 2
                else next(
                    (kw.value for kw in (node.keywords or ()) if kw.arg == "mode"),
                    None,
                )
            )
        ):
            self._report(
                node,
                "unmanaged filesystem access: .open() with write mode " "(use self.cleep_filesystem)",
            )

        self.generic_visit(node)


def scan_file(path: str) -> list[tuple[str, int, str]]:
    """Return list of (path, lineno, message) violations."""
    with open(path, "r", encoding="utf-8") as fd:
        source = fd.read()
    try:
        tree = ast.parse(source, filename=path)
    except SyntaxError as exc:
        return [(path, exc.lineno or 1, "syntax error: %s" % exc.msg)]
    visitor = UnmanagedFilesystemVisitor(path, source.splitlines())
    visitor.visit(tree)
    return [(path, lineno, msg) for lineno, msg in visitor.hits]


def scan_backend(backend_dir: str) -> list[tuple[str, int, str]]:
    hits: list[tuple[str, int, str]] = []
    for root, _dirs, files in os.walk(backend_dir):
        parts = os.path.normpath(root).split(os.sep)
        if "tests" in parts:
            continue
        for name in files:
            if not name.endswith(".py"):
                continue
            hits.extend(scan_file(os.path.join(root, name)))
    return hits
