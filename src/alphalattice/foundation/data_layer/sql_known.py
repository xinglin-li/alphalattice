"""When each value of a statement's answer was known, read from DuckDB's own parse tree.

A column is known at its row's close when its form shows it: a column of a registered view,
arithmetic on columns of one row, a window over the rows of one day, or one ordered by the day that
ends at its own row. Every other form is unsaid, and so is all of an answer whose rows a later day
may have chosen or moved: a join, a group, a limit, a filter on a later row, a day that is not the
view's own. The default is unsaid, so a form this module has never seen is never taken for known.

Beside it stands what a later split does to the value. A price here is in today's shares, each
earlier one divided by the splits made since; so a column has a power of those splits, 1 for a price
and -1 for a count of shares, and an expression has the power its columns give it: 0 for a price
times its volume or over another price of the same name, which no later split changes. A sum of two
powers, a comparison with a number, a value taken across names and every form not read here have
none, and where one of those chose, ordered or dropped the rows, no column of the answer has any.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from fractions import Fraction
from typing import Any, Final

STATEMENT: Final = re.compile(r"\s*(?:--[^\n]*\n\s*)*(?:select|with|from)\b", re.IGNORECASE)
"""The beginning of a table's SQL source, distinct from its name or file."""

_AT_OR_BEFORE: Final = frozenset({"CURRENT_ROW_ROWS", "CURRENT_ROW_RANGE", "CURRENT_ROW_GROUPS"})
_BEFORE: Final = frozenset({"EXPR_PRECEDING_ROWS", "EXPR_PRECEDING_RANGE", "EXPR_PRECEDING_GROUPS"})
_OF_THE_ROWS: Final = frozenset(
    {
        "WINDOW_AGGREGATE",
        "WINDOW_FIRST_VALUE",
        "WINDOW_LAST_VALUE",
        "WINDOW_NTH_VALUE",
    }
)
"""Windows that read their frame, which must end at the row."""
_OF_THE_ORDER: Final = frozenset({"WINDOW_ROW_NUMBER", "WINDOW_RANK", "WINDOW_RANK_DENSE"})
"""Windows that count the rows before."""
_ONE_ROW: Final = frozenset({"COMPARISON", "CONJUNCTION", "OPERATOR", "CASE", "BETWEEN"})
_ORDINARY: Final = frozenset({"ORDER_DEFAULT", "ASCENDING"})
_KEEPS: Final = frozenset(
    {
        "avg", "mean", "sum", "min", "max", "median", "stddev", "stddev_samp", "stddev_pop",
        "first", "last", "any_value", "first_value", "last_value", "nth_value", "lag",
    }
)  # fmt: skip
"""Over rows of one name, these give a value in the power of what they read."""
_SAME: Final = frozenset({"+", "-", "abs", "greatest", "least"})
"""Of one row, these take values of one power and keep it."""
_EXACT: Final = frozenset({"DOUBLE", "FLOAT8"})
"""The kinds a value may be cast to without being rounded at a level."""
_TELLS_APART: Final = frozenset({"VARCHAR", "TEXT", "STRING"})
"""The kinds a key may be cast to with no two of them made one."""
_NONE: Final = Fraction(0)
_HALF: Final = Fraction("1/2")


@dataclass(frozen=True, slots=True)
class Mark:
    """What is said of one column of an answer."""

    said: bool = False
    """Whether its form shows that it was known at its row's close."""
    hides: tuple[str, ...] = ()
    """What misleads in it, by the word that says so."""
    day: bool = False
    """Whether it is the view's own day of the row, as it stands."""
    power: Fraction | None = None
    """The power of the splits made later that its values stand in: 0 where none of them changes
    it, None where its form does not show it."""
    key: str = ""
    """Its name in the view, where the view's rows are told apart by it: the symbol."""
    within: frozenset[str] = frozenset()
    """The keys a row must share with another for a value of a power to be set beside its own."""
    by_name: Mapping[str, Mapping[str, int]] = field(default_factory=dict)
    """Where another column's word says the power, each word's of that column; any other's is 0."""


UNSAID: Final = Mark()
type Marks = dict[str, Mark]


def marks(
    tree: Mapping[str, Any], views: Mapping[str, Marks], scalars: frozenset[str]
) -> list[Mark]:
    """The mark of each column of a statement's answer, in their order; none where the form does
    not say how many there are.

    Args:
        tree: What `json_serialize_sql` gives of the statement.
        views: The registered views, each column with its own mark.
        scalars: DuckDB's functions of one row that give the same each time.
    """
    statements = tree.get("statements") or []
    if len(statements) != 1:
        return []
    return [mark for _, mark in _node(statements[0]["node"], dict(views), scalars)]


def by_the_price_traded(statement: str, tree: Mapping[str, Any]) -> str | None:
    """The statement with each price its filter holds to a number read as it was traded that day,
    which no later split moves; None where it holds none to one. Nothing else in it is changed."""
    text, places = statement.encode(), dict[int, int]()
    for one in _filters(tree):
        if one.get("class") not in {"COMPARISON", "BETWEEN"}:
            continue
        sides = [one.get(side) for side in ("left", "right", "input", "lower", "upper")]
        read = [side for side in sides if side and side.get("class") == "COLUMN_REF"]
        fixed = [side for side in sides if side and side.get("class") == "CONSTANT"]
        if len(read) == 1 and fixed and read[0]["column_names"][-1].lower() == "close":
            places[int(read[0]["query_location"])] = int(read[0]["query_location_length"])
    for at in sorted(places, reverse=True):
        named = re.sub(rb'(?i)"?close"?$', b"close_as_traded", text[at : at + places[at]])
        text = text[:at] + named + text[at + places[at] :]
    return text.decode() if places else None


def _filters(node: Any, inside: bool = False) -> Iterator[Mapping[str, Any]]:
    """Every part of every filter of a statement, those of its subqueries among them."""
    if isinstance(node, Mapping):
        if inside:
            yield node
        for name, part in node.items():
            yield from _filters(part, inside or name in {"where_clause", "qualify"})
    elif isinstance(node, list):
        for part in node:
            yield from _filters(part, inside)


def _node(
    node: Mapping[str, Any], known: Mapping[str, Marks], scalars: frozenset[str]
) -> list[tuple[str, Mark]]:
    """Each column a query gives, by its name, with its mark."""
    known = dict(known)
    for entry in (node.get("cte_map") or {}).get("map", []):
        value = entry["value"]
        query = value.get("query_node") or value.get("query", {}).get("node")
        known[entry["key"].lower()] = _inner(query, known, scalars, value.get("aliases") or [])
    if node.get("type") != "SELECT_NODE":
        return []
    source, columns, name = node.get("from_table") or {}, None, ""
    renamed = source.get("column_name_alias") or []
    if source.get("type") == "BASE_TABLE" and not (
        renamed or source.get("schema_name") or source.get("catalog_name")
    ):
        name = str(source.get("table_name", "")).lower()
        columns = known.get(name)
    elif source.get("type") == "SUBQUERY":
        columns = _inner(source["subquery"]["node"], known, scalars, renamed)
    plain = columns is not None and not source.get("sample")
    row = _Row(columns or {}, scalars, str(source.get("alias") or name).lower())
    given = row.among(_pinned(row, node.get("where_clause")))
    told = given.select(node.get("select_list") or [])
    chosen = (
        plain
        and not node.get("group_expressions")
        and not node.get("having")
        and not node.get("sample")
        and node.get("aggregate_handling", "STANDARD_HANDLING") == "STANDARD_HANDLING"
        and all(_of_its_day(one, told) for one in node.get("modifiers") or [])
        and given.of(node.get("where_clause")).said
        and given.of(node.get("qualify")).said
    )
    days = [mark.day for name, mark in told if name == "day"]
    if not chosen or days not in ([], [True]):
        return [(name, replace(UNSAID, hides=mark.hides)) for name, mark in told]
    if not _rows_stand(node, given, told):
        return [(name, replace(mark, power=None)) for name, mark in told]
    return told


def _pinned(row: _Row, where: Mapping[str, Any] | None) -> Marks:
    """The columns as they stand among the rows of a filter that holds a key to one word: every row
    is then of one name, or of one figure."""
    held: dict[str, str] = {}
    for one in _each_of(where):
        if one.get("type") != "COMPARE_EQUAL":
            continue
        for of, to in ((one["left"], one["right"]), (one["right"], one["left"])):
            word = to.get("literal") or {}  # a number would make one of names cast to it
            named = of.get("class") == "COLUMN_REF" and word.get("kind") == "STRING"
            if named and (key := row.of(of).key):
                held[key] = str(word.get("text", ""))
    found = {}
    for name, mark in row.columns.items():
        for key in mark.by_name.keys() & held.keys():
            power = Fraction(mark.by_name[key].get(held[key], 0))
            mark = replace(mark, power=power, by_name={})
        found[name] = replace(mark, within=mark.within - held.keys())
    return found


def _each_of(where: Mapping[str, Any] | None) -> list[Mapping[str, Any]]:
    """The conditions a filter asks for all of."""
    if not where:
        return []
    if where.get("type") != "CONJUNCTION_AND":
        return [where]
    return [each for one in where.get("children") or [] for each in _each_of(one)]


def _rows_stand(node: Mapping[str, Any], given: _Row, told: Sequence[tuple[str, Mark]]) -> bool:
    """Whether no later split has a say in which rows an answer has, or in their order."""
    if any(given.of(node.get(one)).power != 0 for one in ("where_clause", "qualify")):
        return False
    beside = given.among({**given.columns, **given.named})
    for modifier in node.get("modifiers") or []:
        if modifier.get("type") == "DISTINCT_MODIFIER" and any(m.power != 0 for _, m in told):
            return False
        for one in modifier.get("orders") or []:
            by = one["expression"]
            at = int(by["literal"]["text"]) - 1 if _whole(by) else -1
            # an order reads a name of the answer before the source's own of that name
            read = [told[at][1]] if 0 <= at < len(told) else [given.of(by), beside.of(by)]
            if any(mark.power != 0 for mark in read):
                return False
    return True


def _of_its_day(modifier: Mapping[str, Any], told: Sequence[tuple[str, Mark]]) -> bool:
    """Whether what follows a SELECT leaves each row to its own day: an order, or a DISTINCT over
    every column, all of them known and the view's own day among them. That drops a row for the
    same one of its day alone, where a column that reads ahead would let a later day say how many
    are left."""
    if modifier.get("type") == "DISTINCT_MODIFIER":
        whole = not modifier.get("distinct_on_targets") and all(mark.said for _, mark in told)
        return whole and any(mark.day for _, mark in told)
    return modifier.get("type") == "ORDER_MODIFIER"


def _inner(
    node: Mapping[str, Any] | None,
    known: Mapping[str, Marks],
    scalars: frozenset[str],
    renamed: Sequence[str] = (),
) -> Marks:
    """The columns a query inside another gives, by the names it is given there, else its own; none
    where two go by one name, since which of them is read is then the engine's to say, or where a
    pattern leaves unsaid which column a new name falls to."""
    told = _node(node, known, scalars) if node else []
    if renamed and any(one.get("expr") for one in (node or {}).get("select_list") or []):
        return {}
    names = [*map(str.lower, renamed), *(name for name, _ in told[len(renamed) :])]
    found = dict(zip(names, (mark for _, mark in told), strict=False))
    return found if len(found) == len(told) == len(names) else {}


class _Row:
    """What a query's expressions may read: its source's columns, then its own earlier names."""

    def __init__(self, columns: Marks, scalars: frozenset[str], source: str = "") -> None:
        self.columns, self.scalars = {name.lower(): one for name, one in columns.items()}, scalars
        self.named: Marks = {}
        self.source = source

    def among(self, columns: Marks) -> _Row:
        """The same source, its columns as they stand among the rows that a filter leaves."""
        return _Row(columns, self.scalars, self.source)

    def _read(self, names: Sequence[str]) -> Mark:
        """The column a name reads: the source's own before one named beside it. A name after
        anything else than the source is a field of some value, and unsaid."""
        *before, name = [str(one).lower() for one in names]
        if before not in ([], [self.source]):
            return UNSAID
        beside = None if before else self.named.get(name)
        return self.columns.get(name) or beside or UNSAID

    def select(self, items: Iterable[Mapping[str, Any]]) -> list[tuple[str, Mark]]:
        told: list[tuple[str, Mark]] = []
        for item in items:
            if item.get("class") == "STAR":
                told += self._star(item)
                continue
            mark = self.of(item)
            name = item.get("alias") or (item.get("column_names") or [""])[-1]
            self.named[str(name).lower()] = mark
            told.append((str(name).lower(), mark))
        return told

    def _star(self, item: Mapping[str, Any]) -> list[tuple[str, Mark]]:
        left_out = {str(one).lower() for one in item.get("exclude_list") or []}
        left_out |= {one["column"].lower() for one in item.get("qualified_exclude_list") or []}
        odd = item.get("replace_list") or item.get("expr") or item.get("rename_list")
        return [
            (name, UNSAID if odd else mark)
            for name, mark in self.columns.items()
            if name not in left_out
        ]

    def of(self, node: Mapping[str, Any] | None) -> Mark:
        """The mark of an expression; one that is not there reads nothing."""
        if not node:
            return Mark(said=True, power=_NONE)
        kind = node.get("class")
        if kind == "COLUMN_REF":
            return self._read(node["column_names"])
        if kind == "CONSTANT":
            return Mark(said=True, power=_NONE)
        if kind == "CAST":
            return self._cast(node)
        parts = self._parts(node)
        if kind == "WINDOW":
            return self._window(node)
        if kind == "FUNCTION":
            plain = node.get("function_name") in self.scalars and not node.get("filter")
            if not plain:
                return replace(UNSAID, hides=_all(parts).hides)
            return replace(_all(parts), power=self._worked(node, parts))
        if kind not in _ONE_ROW:
            return UNSAID
        return replace(_all(parts), power=self._weighed(node, parts))

    def _cast(self, node: Mapping[str, Any]) -> Mark:
        """A value in another kind: the day and a key are still those only where no two of them can
        become one, and what a later split changes keeps its power only where nothing is rounded."""
        cast, kind = self.of(node.get("child")), node.get("type_expr") or {}
        to = "" if kind.get("children") else str(kind.get("type_name", "")).upper()
        cast = replace(cast, day=cast.day and to == "DATE", key=cast.key * (to in _TELLS_APART))
        if cast.power == 0 or to in _EXACT:
            return cast
        return replace(cast, power=None, by_name={})

    def _alike(self, nodes: Iterable[Mapping[str, Any] | None]) -> Fraction | None:
        """The one power several values share; 0 and no value at all are of any."""
        read = [self.of(one).power for one in nodes if one and not _nothing(one)]
        return (read[0] if read else _NONE) if len({*read}) <= 1 else None

    def _worked(self, node: Mapping[str, Any], parts: Sequence[Mark]) -> Fraction | None:
        """The power of a function of one row."""
        if all(one.power == 0 for one in parts):
            return _NONE
        name, own = node.get("function_name"), _given(node)
        powers = [self.of(one).power for one in own]
        if None in powers or not powers:
            return None
        if name in _SAME:
            return self._alike(own)
        first, *rest = [one for one in powers if one is not None]
        if name == "*":
            return first + sum(rest, _NONE)
        if name == "/":
            return first - sum(rest, _NONE)
        return first * _HALF if name == "sqrt" else None

    def _weighed(self, node: Mapping[str, Any], parts: Sequence[Mark]) -> Fraction | None:
        """The power of a comparison, a choice or a form of one row: values of one power stand to
        each other as they did whatever that power is, and a choice between them keeps it."""
        if all(one.power == 0 for one in parts):
            return _NONE
        kind, form = node.get("class"), node.get("type")
        if kind == "COMPARISON":
            return None if self._alike([node["left"], node["right"]]) is None else _NONE
        if kind == "BETWEEN":
            own = [node.get(one) for one in ("input", "lower", "upper")]
            return None if self._alike(own) is None else _NONE
        if form in {"OPERATOR_IS_NULL", "OPERATOR_IS_NOT_NULL"}:
            return None if any(one.power is None for one in parts) else _NONE
        if form == "OPERATOR_COALESCE":
            return self._alike(node.get("children") or [])
        if kind == "CASE":
            asked = node.get("case_checks") or []
            if any(self.of(one["when_expr"]).power != 0 for one in asked):
                return None
            return self._alike([*(one["then_expr"] for one in asked), node.get("else_expr")])
        return None

    def _parts(self, node: Mapping[str, Any]) -> list[Mark]:
        """The marks of every expression directly inside one."""
        found = []
        for value in node.values():
            for one in value if isinstance(value, list) else [value]:
                if isinstance(one, Mapping):
                    if "class" in one:
                        found.append(self.of(one))
                    elif "expression" in one or "when_expr" in one:
                        found += self._parts(one)
        return found

    def _window(self, node: Mapping[str, Any]) -> Mark:
        parts = _all(self._parts(node))
        unsaid = replace(UNSAID, hides=parts.hides)
        if not parts.said:
            return unsaid
        parts = replace(parts, power=self._over(node))
        if any(self.of(one).day for one in node.get("partitions") or []):
            return parts  # every row it reads is of the row's own day
        orders = node.get("orders") or []
        if len(orders) != 1 or orders[0].get("type") not in _ORDINARY:
            return unsaid
        if not self.of(orders[0]["expression"]).day:
            return unsaid
        kind, end = node.get("type"), node.get("end")
        ends = end in _AT_OR_BEFORE or (end in _BEFORE and _whole(node.get("end_expr")))
        if kind in _OF_THE_ORDER or (kind in _OF_THE_ROWS and ends):
            return parts
        return parts if kind == "WINDOW_LAG" and self._back(node) else unsaid

    def _over(self, node: Mapping[str, Any]) -> Fraction | None:
        """The power of what a window gives. Rows chosen or ordered by a value that a later split
        changes give none, nor do rows of several names where what is read of them is such."""
        beside = [
            *(node.get("partitions") or []),
            *(one["expression"] for one in node.get("orders") or []),
            *(one["expression"] for one in node.get("arg_orders") or []),
            *(node.get(one) for one in ("filter_expr", "start_expr", "end_expr", "offset_expr")),
        ]
        if any(self.of(one).power != 0 for one in beside):
            return None
        own = _given(node)
        read = [self.of(one) for one in own]
        if all(one.power == 0 for one in read):
            return _NONE
        keys = {self.of(one).key for one in node.get("partitions") or []}
        if any(one.power is None or not one.within <= keys for one in read):
            return None
        name = str(node.get("function_name"))
        if name == "corr":
            return _NONE
        if name == "lag" and own[2:]:
            return self._alike([own[0], *own[2:]])
        of, *how = read
        return of.power if name in _KEEPS and all(one.power == 0 for one in how) else None

    def _back(self, node: Mapping[str, Any]) -> bool:
        """Whether a LAG reaches back: by one, or by a whole number written out."""
        own = _given(node)
        offset = node.get("offset_expr") or (own[1] if len(own) > 1 else None)
        return offset is None or _whole(offset)


def _all(parts: Sequence[Mark]) -> Mark:
    hides = tuple(dict.fromkeys(word for one in parts for word in one.hides))
    within = frozenset(key for one in parts for key in one.within)
    return Mark(all(one.said for one in parts), hides, within=within)


def _given(node: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """What a function or a window is given, in its order."""
    own = [one.get("expression") for one in node.get("arguments") or []]
    return [one for one in own or node.get("children") or [] if one]


def _nothing(node: Mapping[str, Any]) -> bool:
    """Whether an expression is 0 or no value, written out."""
    literal = node.get("literal") or {}
    return node.get("class") == "CONSTANT" and (
        literal.get("kind") == "NULL_LITERAL" or str(literal.get("text", "")) in {"0", "0.0", "0."}
    )


def _whole(node: Mapping[str, Any] | None) -> bool:
    """Whether an expression is a whole number from 0, written out."""
    text = str(((node or {}).get("literal") or {}).get("text", ""))
    return (node or {}).get("class") == "CONSTANT" and text.isdigit()


__all__ = ["UNSAID", "Mark", "marks"]
