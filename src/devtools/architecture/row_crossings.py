"""Row-wise crossings out of the engines: each ``to_pylist()`` and ``fetchall()`` call, counted,
and the other forms that turn columnar data into Python rows (``conversions``).

Bulk data stays columnar (engineering.md): a result leaves DuckDB or Arrow as Arrow or NumPy,
and Python touches single rows only for a decision or for the person. The commit holds these
counts per file to a baseline that only falls (scripts/check_counts.py), so a new crossing comes
in only when another is removed. Calls are read with Python's ast: the name inside a string or a
comment is never one, and an Arrow fetch (``to_arrow_table``, ``fetch_arrow_table``, ``fetchnumpy``)
is not counted.

``conversions`` names each other form by its rule ``row-conversion[form]``. It credits a read of
one record by its named forms (``SINGLE_RECORD``) and refuses by name every form it does not credit.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass

CROSSINGS = frozenset({"to_pylist", "fetchall"})
"""The calls that turn a table into Python rows."""

ROWS = frozenset({*CROSSINGS, "fetchmany", "iterrows", "itertuples"})
"""The calls whose result a loop walks row by row."""

COLUMNS = frozenset({"tolist", "to_pylist", "to_list", "to_numpy", "column"})
"""The calls that project one column; a ``zip`` over one walks a table's rows."""

SINGLE_RECORD = (
    "fetchone() or storage.first() outside a loop",
    "one bounded SQL control or DuckDB INSERT effects count in Data and Market storage",
    "fetchmany(1)",
    "as_py() outside a loop, or on one cell indexed by a constant (column[0].as_py())",
)
"""The single-record reads ``conversions`` credits: one record, never a walk over rows."""

_SCALAR_CONTROL_OWNERS = (
    "src/alphalattice/foundation/data_layer/",
    "src/alphalattice/foundation/market_data_ops/",
)

REPAIRS = {
    "fetchone-in-loop": ("a fetchone() or storage.first() per loop turn reads rows one at a time"),
    "fetchmany": "fetchmany() of more than one row",
    "as_py-in-loop": "an as_py() per loop turn converts a column a value at a time",
    "iterrows": "a DataFrame walked by iterrows()",
    "itertuples": "a DataFrame walked by itertuples()",
    "execute-iteration": "a loop or comprehension over a cursor's rows",
    "per-row-object": "an object built for each row of a table",
}
"""Each counted form, as its refusal names it."""

_LOOPS = (
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.ListComp,
    ast.SetComp,
    ast.DictComp,
    ast.GeneratorExp,
)
_SCOPES = (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)


@dataclass(frozen=True)
class Finding:
    """One row-wise crossing: where, and its rule ``row-crossing[call]`` or
    ``row-conversion[form]``."""

    path: str
    line: int
    rule: str

    @property
    def message(self) -> str:
        """The repair, as the refusal says it."""
        form = self.rule.partition("[")[2].removesuffix("]")
        if self.rule.startswith("row-conversion["):
            return f"{REPAIRS[form]}: keep the data as Arrow or NumPy, or remove another one"
        return f"a new {form}(): keep the result as Arrow or NumPy, or remove another crossing"


def _called(node: ast.AST | None) -> str | None:
    """The method name of a ``x.name(...)`` call, else none."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        return node.func.attr
    return None


def findings(path: str, text: str, tree: ast.Module | None = None) -> list[Finding]:
    """Every ``to_pylist()`` and ``fetchall()`` call in one Python source (``tree``, when the
    caller has parsed ``text`` already)."""
    return [
        Finding(path, node.lineno, f"row-crossing[{node.func.attr}]")
        for node in ast.walk(ast.parse(text, path) if tree is None else tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in CROSSINGS
    ]


_Placed = tuple[ast.AST, tuple[ast.AST, ...], ast.AST]


def _placed(tree: ast.Module) -> list[_Placed]:
    """Each node with the loops around it up to its function, and that function (or module). A
    loop's own iterable (a for's, a comprehension's first) is evaluated once, outside the loop."""
    placed: list[_Placed] = []
    stack: list[_Placed] = [(tree, (), tree)]
    outside: dict[ast.AST, tuple[ast.AST, ...]] = {}
    while stack:
        node, loops, scope = stack.pop()
        loops = outside.pop(node, loops)
        placed.append((node, loops, scope))
        if isinstance(node, (ast.For, ast.AsyncFor)):
            outside[node.iter] = loops
        elif isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            outside[node.generators[0].iter] = loops
        if isinstance(node, _SCOPES) and node is not tree:
            loops, scope = (), node
        elif isinstance(node, _LOOPS):
            loops = (*loops, node)
        stack.extend((child, loops, scope) for child in ast.iter_child_nodes(node))
    return placed


def _iters(loop: ast.AST) -> list[ast.expr]:
    """What a for statement or a comprehension iterates."""
    if isinstance(loop, (ast.For, ast.AsyncFor)):
        return [loop.iter]
    return [g.iter for g in getattr(loop, "generators", [])]


def _column(node: ast.AST, bound: set[str]) -> bool:
    """Whether ``node`` is one column of a table: a projection (``frame["c"]``, ``.tolist()``,
    ``.column(i)``), a name bound to one or to a list of them, or such a list unpacked."""
    if isinstance(node, ast.Starred):
        return _column(node.value, bound)
    if isinstance(node, ast.Name):
        return node.id in bound
    if isinstance(node, ast.Subscript):
        return isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str)
    return _called(node) in COLUMNS


def _is_run(node: ast.AST | None) -> bool:
    """Recognize the DuckDB runner used by the storage owner for scoped statements."""
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "run"


def _single_result(call: ast.Call, *, storage_first: bool) -> bool:
    """Credit the declared SQL shapes that produce at most one control row."""
    if storage_first:
        query = call.args[0] if call.args else None
    else:
        query = call.func.value if isinstance(call.func, ast.Attribute) else None
    if not isinstance(query, ast.Call) or not query.args:
        return False
    if _called(query) != "execute" and not (storage_first and _is_run(query)):
        return False
    statement = query.args[0]
    if isinstance(statement, ast.Constant) and isinstance(statement.value, str):
        text = statement.value
    elif isinstance(statement, ast.JoinedStr):
        text = "".join(
            node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else "?"
            for node in statement.values
        )
    else:
        return False
    if any(delimiter in text for delimiter in ("--", "/*", ";")):
        return False
    text = " ".join(text.upper().split())
    if text.startswith("SELECT ") and text.endswith(" LIMIT 1"):
        return True
    if any(quote in text for quote in ("'", '"')):
        return False  # only the unquoted aggregate and effect-counter forms below
    level = _outer_sql(text)
    if level is None:
        return False
    keywords = set(re.findall(r"[A-Z_][A-Z_0-9]*", level))
    if storage_first and level.startswith(("INSERT INTO ", "INSERT OR REPLACE INTO ")):
        return "RETURNING" not in keywords
    if keywords & {"GROUP", "OVER", "UNION", "INTERSECT", "EXCEPT"}:
        return False
    if level.startswith("SELECT COUNT() FROM "):
        return True
    level = level.replace("EXISTS (SELECT)", "EXISTS()").replace("EXISTS(SELECT)", "EXISTS()")
    level = level.replace("EXISTS ()", "EXISTS()")
    return level in {"SELECT EXISTS()", "SELECT EXISTS() OR EXISTS()", "SELECT (SELECT), (SELECT)"}


def _outer_sql(text: str) -> str | None:
    """Keep the SQL outside and distinguish scalar subqueries from other parentheses."""
    outer: list[str] = []
    depth = 0
    for offset, char in enumerate(text):
        if char == "(":
            if depth == 0:
                subquery = text.startswith(("SELECT ", " SELECT "), offset + 1)
                outer.append("(SELECT)" if subquery else "()")
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                return None
        elif depth == 0:
            outer.append(char)
    return "".join(outer) if depth == 0 else None


def conversions(path: str, text: str, tree: ast.Module | None = None) -> list[Finding]:
    """Every form outside ``findings`` that turns columnar data into Python rows, in one Python
    source (``tree``, when the caller has parsed it already); the ``SINGLE_RECORD`` forms are
    credited and not counted."""
    placed = _placed(ast.parse(text, path) if tree is None else tree)
    scalar_controls = path.startswith(_SCALAR_CONTROL_OWNERS)
    walked: dict[ast.AST, set[str]] = {}  # each scope's names bound to a row-yielding call
    columns: dict[ast.AST, set[str]] = {}  # each scope's names bound to a column, or a list of them
    raised: set[ast.AST] = set()
    for node, _, scope in placed:
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            names = node.targets if isinstance(node, ast.Assign) else [node.target]
            value, held = node.value, set()
            if _called(value) in ROWS:
                held = walked.setdefault(scope, set())
            elif _column(value, set()) or (
                isinstance(value, ast.ListComp) and _column(value.elt, set())
            ):
                held = columns.setdefault(scope, set())
            held.update(n.id for n in names if isinstance(n, ast.Name))
        elif isinstance(node, ast.Raise) and node.exc is not None:
            raised.add(node.exc)

    def over_rows(loop: ast.AST, scope: ast.AST) -> bool:
        """Whether ``loop`` walks the rows of a table: a row-yielding call, a name bound to one,
        or a ``zip`` of a table's columns (a zip of other lists is not one)."""
        bound = columns.get(scope, set())
        return any(
            _called(it) in ROWS
            or (isinstance(it, ast.Name) and it.id in walked.get(scope, ()))
            or (
                isinstance(it, ast.Call)
                and isinstance(it.func, ast.Name)
                and it.func.id == "zip"
                and any(_column(arg, bound) for arg in it.args)
            )
            for it in _iters(loop)
        )

    found = []
    for node, loops, scope in placed:
        if isinstance(node, _LOOPS):  # one finding for each cursor the loop iterates, at its line
            found += [
                Finding(path, it.lineno, "row-conversion[execute-iteration]")
                for it in _iters(node)
                if _called(it) == "execute"
            ]
        if not isinstance(node, ast.Call):
            continue
        name, form = _called(node), None
        storage_first = (
            name == "first"
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "storage"
        )
        if (name == "fetchone" or storage_first) and loops:
            controls = columns.get(scope, set())
            control = scalar_controls and all(
                not isinstance(loop, ast.While)
                and not over_rows(loop, scope)
                and not any(_column(source, controls) for source in _iters(loop))
                for loop in loops
            )
            if not (control and _single_result(node, storage_first=storage_first)):
                form = "fetchone-in-loop"
        elif name == "fetchmany":
            one = node.args and isinstance(node.args[0], ast.Constant) and node.args[0].value == 1
            form = None if one else "fetchmany"
        elif name == "as_py" and loops and isinstance(node.func, ast.Attribute):
            cell = node.func.value
            index = cell.slice if isinstance(cell, ast.Subscript) else None
            fixed = isinstance(index, ast.Constant) or (
                isinstance(index, ast.UnaryOp)
                and isinstance(index.op, ast.USub)
                and isinstance(index.operand, ast.Constant)
                and type(index.operand.value) is int
            )
            form = None if fixed else "as_py-in-loop"
        elif name in {"iterrows", "itertuples"}:
            form = name
        callee = node.func.id if isinstance(node.func, ast.Name) else name or ""
        if (
            form is None
            and callee[:1].isupper()
            and node not in raised
            and any(over_rows(loop, scope) for loop in loops)
        ):
            form = "per-row-object"
        if form:
            found.append(Finding(path, node.lineno, f"row-conversion[{form}]"))
    return sorted(found, key=lambda finding: finding.line)
