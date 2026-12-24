"""The one walk of a syntax tree every whole-tree scan shares (devtools.architecture.structural)."""

from __future__ import annotations

import ast
import gc
from typing import get_args

import pytest

from devtools.architecture.structural import _NODE_FIELDS, _PLAIN_FIELDS, _walked, collector_paused

TEST_SOURCE = "src/devtools/architecture/structural.py"
UNREAD = (ast.expr_context, ast.operator, ast.unaryop, ast.boolop, ast.cmpop)
"""What the walk leaves out: a rule reads these from their owner's own fields."""
SAMPLE = b"""
@decorated(deep=1)
class Kept(Base, metaclass=Meta):
    size: int = 3
    def read(self, *names, limit=None, **rest) -> int:
        try:
            with open(names[0]) as held, other():
                total = [x + 1 for x in held if x and not x.gone]
        except (OSError, ValueError) as error:
            raise Refused(f"no {error!r:>{limit}}") from error
        else:
            total += (lambda y: -y)(1 if 1 < limit <= 9 else 2)
        finally:
            del names
        match total:
            case {"a": [1, *more], **others} | Point(x=0) as found if more:
                return await_(found)
        while (step := next(total)): yield step
"""


@pytest.mark.proves("architecture.a_scan_reads_each_tree_once")
def test_the_shared_walk_leaves_out_no_node_a_rule_looks_for() -> None:
    """Every field left out holds a context, an operator or no node, for each kind of node this
    Python has; a module's nodes then come in ``ast.walk``'s order."""
    hidden = {
        f"{kind.__name__}.{name}: {held.__name__}"
        for kind in _NODE_FIELDS
        for name in _PLAIN_FIELDS & {*kind._fields}
        for held in get_args(kind._field_types[name]) or (kind._field_types[name],)
        if issubclass(held, ast.AST) and not issubclass(held, UNREAD)
    }
    assert not hidden
    walked = _walked(SAMPLE).nodes
    every = [node for node in ast.walk(ast.parse(SAMPLE)) if not isinstance(node, UNREAD)]
    assert [ast.dump(node) for node in walked] == [ast.dump(node) for node in every]


@pytest.mark.proves("architecture.a_scan_reads_each_tree_once")
def test_the_collector_runs_again_after_a_file_that_could_not_be_read() -> None:
    assert gc.isenabled()
    with collector_paused():
        with collector_paused():  # a scan inside another leaves it off
            pass
        assert not gc.isenabled()
    with pytest.raises(SyntaxError), collector_paused():
        ast.parse("def")
    assert gc.isenabled()
