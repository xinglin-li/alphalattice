"""When each value of a statement's answer was known, read from DuckDB's own parse tree.

A column is known at its row's close when its form shows it: a column of a registered view,
arithmetic on columns of one row, a window over the rows of one day, or one ordered by the day that
ends at its own row. Every other form is unsaid, and so is all of an answer whose rows a later day
may have chosen or moved: a join, a group, a limit, a filter on a later row, a day that is not the
view's own. The default is unsaid, so a form this module has never seen is never taken for known.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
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


@dataclass(frozen=True, slots=True)
class Mark:
    """What is said of one column of an answer."""

    said: bool = False
    """Whether its form shows that it was known at its row's close."""
    hides: tuple[str, ...] = ()
    """What misleads in it, by the word that says so."""
    day: bool = False
    """Whether it is the view's own day of the row, as it stands."""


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


def _node(
    node: Mapping[str, Any], known: Mapping[str, Marks], scalars: frozenset[str]
) -> list[tuple[str, Mark]]:
    """Each column a query gives, by its name, with its mark."""
    known = dict(known)
    for entry in (node.get("cte_map") or {}).get("map", []):
        query = entry["value"].get("query_node") or entry["value"].get("query", {}).get("node")
        known[entry["key"].lower()] = _inner(query, known, scalars)
    if node.get("type") != "SELECT_NODE":
        return []
    source, columns = node.get("from_table") or {}, None
    if source.get("type") == "BASE_TABLE" and not source.get("sample"):
        columns = known.get(str(source.get("table_name", "")).lower())
    elif source.get("type") == "SUBQUERY":
        columns = _inner(source["subquery"]["node"], known, scalars)
    plain = columns is not None and not source.get("column_name_alias")
    given = _Row(columns or {}, scalars)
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
    return told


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
    node: Mapping[str, Any] | None, known: Mapping[str, Marks], scalars: frozenset[str]
) -> Marks:
    """The columns a query inside another gives, by name; none where two go by one name, since
    which of them is read is then the engine's to say."""
    told = _node(node, known, scalars) if node else []
    found = dict(told)
    return found if len(found) == len(told) else {}


class _Row:
    """What a query's expressions may read: its source's columns, then its own earlier names."""

    def __init__(self, columns: Marks, scalars: frozenset[str]) -> None:
        self.columns, self.scalars = {name.lower(): one for name, one in columns.items()}, scalars
        self.named: Marks = {}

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
        odd = item.get("replace_list") or item.get("expr") or item.get("rename_list")
        return [
            (name, UNSAID if odd else mark)
            for name, mark in self.columns.items()
            if name not in left_out
        ]

    def of(self, node: Mapping[str, Any] | None) -> Mark:
        """The mark of an expression; one that is not there reads nothing."""
        if not node:
            return Mark(said=True)
        kind = node.get("class")
        if kind == "COLUMN_REF":
            name = str(node["column_names"][-1]).lower()
            return self.columns.get(name) or self.named.get(name) or UNSAID
        if kind == "CONSTANT":
            return Mark(said=True)
        if kind == "CAST":
            return self.of(node.get("child"))
        parts = self._parts(node)
        if kind == "WINDOW":
            return self._window(node)
        if kind == "FUNCTION":
            plain = node.get("function_name") in self.scalars and not node.get("filter")
            return _all(parts) if plain else replace(UNSAID, hides=_all(parts).hides)
        return _all(parts) if kind in _ONE_ROW else UNSAID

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

    def _back(self, node: Mapping[str, Any]) -> bool:
        """Whether a LAG reaches back: by one, or by a whole number written out."""
        own = [one.get("expression") for one in node.get("arguments") or []]
        offset = node.get("offset_expr") or (own[1] if len(own) > 1 else None)
        return offset is None or _whole(offset)


def _all(parts: Sequence[Mark]) -> Mark:
    hides = tuple(dict.fromkeys(word for one in parts for word in one.hides))
    return Mark(all(one.said for one in parts), hides)


def _whole(node: Mapping[str, Any] | None) -> bool:
    """Whether an expression is a whole number from 0, written out."""
    text = str(((node or {}).get("literal") or {}).get("text", ""))
    return (node or {}).get("class") == "CONSTANT" and text.isdigit()


__all__ = ["UNSAID", "Mark", "marks"]
