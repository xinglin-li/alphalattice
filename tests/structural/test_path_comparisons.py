"""Folder comparisons use the kernel's path spelling on every platform."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[2] / "src" / "alphalattice"
TEST_SCOPE = "whole-tree"


def _uses_path_resolve(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "resolve"
        and not node.args
    )


def _raw_comparisons(source: str) -> list[int]:
    lines = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in {"is_relative_to", "relative_to"} and any(
                _uses_path_resolve(part) for part in (node.func.value, *node.args)
            ):
                lines.append(node.lineno)
            if node.func.attr == "realpath" and ast.unparse(node.func.value) == "os.path":
                lines.append(node.lineno)
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            left, right = node.left, node.comparators[0]
            if _uses_path_resolve(left) and (
                _uses_path_resolve(right)
                or ast.unparse(left.func.value) == ast.unparse(right)
                or (
                    isinstance(right, ast.Attribute)
                    and right.attr == "parents"
                    and _uses_path_resolve(right.value)
                )
            ):
                lines.append(node.lineno)
    return lines


@pytest.mark.proves("architecture.folder_comparisons_use_the_kernel")
def test_folder_checks_use_the_kernel_path_owner():
    """A second realpath spelling must never decide whether a folder contains a path."""
    _guard_examples()
    owner = SOURCE / "kernel" / "files" / "paths.py"
    offenders = [
        f"{path.relative_to(SOURCE).as_posix()}:{line}"
        for path in SOURCE.rglob("*.py")
        if path != owner
        for line in _raw_comparisons(path.read_text(encoding="utf-8"))
    ]
    assert not offenders, "Compare with kernel.files.paths: " + ", ".join(offenders)


def _guard_examples():
    """Reject raw filesystem comparisons and permit path resolution for I/O."""
    assert _raw_comparisons("inside = path.resolve().is_relative_to(root)") == [1]
    assert _raw_comparisons("real = os.path.realpath(path)") == [1]
    assert _raw_comparisons("allowed = folder.resolve() == folder") == [1]
    assert (
        _raw_comparisons("inside = resolved_path(path).is_relative_to(path_spelling(root))") == []
    )
    assert _raw_comparisons("with_open = folder.resolve().open()") == []
