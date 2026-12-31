"""Every world table by its name: catalog.sql's eleven, and those a file of schema/tables declares.

A declared table is one file. It says what the table's columns are and mean, what names a row, the
day a row is known from, the order that judges two versions of a key, what a row must satisfy and
the view a question reads, in the words of the Open Data Contract Standard; what that standard has
no word for stands in its `customProperties`, under the names of `_OWN` and `_COLUMN_OWN`.
StorePort makes the table at its first admission, and every session that reads the world binds it
by the id the log registered (`views`), so no line of this package names a declared table.
"""

from __future__ import annotations

import json
import re
from collections import ChainMap
from collections.abc import Iterator, Mapping, Sequence
from fractions import Fraction
from importlib import resources
from typing import Any, Final, NamedTuple

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import sql_known
from alphalattice.foundation.data_layer.root import schema_text
from alphalattice.kernel import storage
from alphalattice.protocols.research_authoring.selection import (
    DOCUMENT_ERROR,
    load_safe_yaml_document,
)

_KNOWN_LINE: Final = (
    "The first trading day at whose close this row was public and stood here as it reads. Judge it"
    " from this day's close, never an earlier one's; empty until that day is held here."
)
TYPES: Final = {
    **{kind: kind for kind in ("VARCHAR", "UUID", "BOOLEAN", "INTEGER", "BIGINT", "DOUBLE")},
    "DATE": "DATE",
    "TIMESTAMPTZ": "TIMESTAMP WITH TIME ZONE",
}
"""The types a declared column may have, each as the catalog names it."""
WRITTEN: Final = {
    "version_id": "UUID",
    "known_at": TYPES["TIMESTAMPTZ"],
    "known_asof": TYPES["TIMESTAMPTZ"],
    "retracted": "BOOLEAN",
    "admission_id": "VARCHAR",
}
"""The columns every declared table has besides its own: its versions', which StorePort writes, and
`retracted`, which a row may carry."""
_OWN: Final = frozenset({"knownFrom", "knownLagSeconds", "marketClose", "judgedBy", "source"})
_FORM_OWN: Final = frozenset({"rowForm", "valueColumn", "sessionDate"})
KNOWN_DAY: Final = "known_day"
"""The first session at whose close a declared table's row was known here, by its own version."""
_COLUMN_OWN: Final = frozenset({"unit", "body", "compared", "identity", "permanence"})
_VIEW_OWN: Final = frozenset({"days", "marks", "asks", "statement"})
_NAME: Final = re.compile(r"[a-z][a-z0-9_]{1,62}")
_MADE: Final = re.compile(
    r"^CREATE (?:TABLE|VIEW|MACRO)(?: IF NOT EXISTS)? (?:\w+\.)*(\w+)", re.IGNORECASE | re.MULTILINE
)
FATES: Final = frozenset({"admit", "same", "older", "equal_time", "rewritten", "held_opening"})
"""What the judging already says of a row, which no check's word may be."""


class Column(NamedTuple):
    """One declared column: its type as the catalog names it, whether every row has it, whether it
    is of the fact (`compared`) or of how its source wrote it, its line and a number's unit."""

    kind: str
    required: bool
    compared: bool
    body: bool
    line: str
    unit: str | None


class View(NamedTuple):
    """The view a question reads a declared table by: its entry in the register, and its SELECT,
    None where it is the table's own columns as they stand now."""

    name: str
    entry: dict[str, Any]
    statement: str | None


class Declared(NamedTuple):
    """What a file says of its table besides its key."""

    version: int
    line: str
    columns: dict[str, Column]
    known: str
    lag_seconds: int
    judged_by: str
    source: str
    checks: dict[str, str]
    view: View | None
    value_column: str | None = None
    session_date: str | None = None
    market_close: bool = False
    """Whether a row's own day begins to count at the close of the first session on or after it, in
    its listing's own market."""

    def shape(self, key: Sequence[str]) -> dict[str, Any]:
        """What the version is of, as the log keeps it: no word that only explains."""
        return {
            "version": self.version,
            "columns": {
                name: [column.kind, column.required, column.compared, column.body]
                for name, column in self.columns.items()
            },
            "key": list(key),
            "known_from": self.known,
            "lag_seconds": self.lag_seconds,
            "judged_by": self.judged_by,
            "source": self.source,
            "checks": self.checks,
            "keep": "forever" if self.value_column is None else "source_terms",
        } | ({"market_close": True} if self.market_close else {})

    def words(self) -> dict[str, str]:
        """Each condition a row must meet by the word its refusal is counted under: that a
        required column has a value, then the file's own checks."""
        needed = {
            f"no_{n}": f"{n} IS NOT NULL" for n, said in self.columns.items() if said.required
        }
        return needed | self.checks


class WorldTable(NamedTuple):
    """How StorePort admits a world table's rows."""

    name: str
    key: tuple[str, ...]
    valid: tuple[str, ...] = ()
    """What a legacy batch's lag rule counts from: the first of these a row has, so an interval's
    closing version is known only from its end. Empty where the table takes no legacy batch."""
    marketed: bool = True
    """Whether a legacy row is known from a session's close; a document is from its valid time."""
    timed: bool = False
    """Whether each row carries its source's own last write of the value (`source_observed_at`),
    which orders it against the version held; the time is never content."""
    part: str | None = None
    """The date column whose year partitions the table, as catalog.sql sets it."""
    bodies: tuple[str, ...] = ()
    """The columns that name a body under blobs/, which a backup takes with the row."""
    declared: Declared | None = None


class Registered(NamedTuple):
    """A world table's lineage in the log, and the newest version of its file registered there."""

    identity: str
    version: int


def _invalid(name: str, why: str) -> DataError:
    return DataError(
        f"the table declared in {name} {why}; correct the file, then open the store again",
        code="data_layer.declaration_invalid",
    )


def _own(name: str, entry: Mapping[str, Any], allowed: frozenset[str]) -> dict[str, Any]:
    """An element's `customProperties` by name, refused when one is not ours or is said twice."""
    said = entry.get("customProperties", ())
    found = {one["property"]: one["value"] for one in said}
    if len(found) != len(said):
        raise _invalid(name, "says one of its customProperties twice")
    if unknown := sorted(found.keys() - allowed):
        raise _invalid(name, f"says {', '.join(unknown)}, which nothing here reads")
    return found


def _only(name: str, entry: Mapping[str, Any], allowed: str) -> None:
    if unknown := sorted(entry.keys() - {*allowed.split(), "customProperties"}):
        raise _invalid(name, f"says {', '.join(unknown)}, which nothing here reads")


def _column(name: str, entry: Mapping[str, Any]) -> Column:
    _only(name, entry, "name logicalType physicalType required primaryKey primaryKeyPosition"
          " description")  # fmt: skip
    own = _own(name, entry, _COLUMN_OWN)
    kind = TYPES.get(entry["physicalType"])
    if kind is None or not _NAME.fullmatch(entry["name"]) or entry["name"] in WRITTEN:
        raise _invalid(
            name,
            f"has a column {entry['name']} of {entry['physicalType']}; a column is named in small"
            f" letters, by no name the store writes ({', '.join(WRITTEN)}), and is one of"
            f" {', '.join(TYPES)}",
        )
    line = " ".join(entry["description"].split())
    required, compared = entry.get("required", False), own.get("compared", True)
    unit = own.get("unit")
    if unit is None and kind in {"INTEGER", "BIGINT", "DOUBLE"}:
        raise _invalid(name, f"has a number {entry['name']} with no unit")
    return Column(kind, required, compared, own.get("body", False), line, unit)


def _view(name: str, entry: Mapping[str, Any], columns: Mapping[str, Column]) -> View:
    _only(name, entry, "name physicalType description synonyms properties")
    own = _own(name, entry, _VIEW_OWN)
    marks = dict(own["marks"])
    if unknown := sorted(marks.keys() - {"unsaid", "hides", "shares", "own"}):
        raise _invalid(name, f"says {', '.join(unknown)}, which nothing here reads")
    unsaid, hides = [*marks.get("unsaid", ())], dict(marks.get("hides", {}))
    lines = {
        one["name"]: " ".join(one["description"].split()) for one in entry.get("properties", ())
    } or {
        column: said.line if said.unit is None else f"{said.line} In {said.unit}."
        for column, said in columns.items()
    }
    lines.setdefault(KNOWN_DAY, _KNOWN_LINE)  # of every view, whether its file names it or not
    register = {
        "line": " ".join(entry["description"].split()),
        "columns": lines,
        "marks": {
            "day": KNOWN_DAY,
            "unsaid": unsaid,
            "hides": hides,
            **{one: marks[one] for one in ("shares", "own") if one in marks},
        },
        "days": own["days"],
        "also": [one["synonym"] for one in entry.get("synonyms", ())],
        "asks": [[one["question"], " ".join(one["statement"].split())] for one in own["asks"]],
    }
    return View(entry["name"], register, own.get("statement"))


def read(name: str, text: str) -> WorldTable:
    """The table one file declares. Refused as `data_layer.declaration_invalid`, naming the file
    and what is wrong in it: a word nothing here reads, a key, a day or an order that is no
    required column, and a promise the store does not keep (`forever` is the one it does)."""
    try:
        document = load_safe_yaml_document(text)
        _only(name, document, "apiVersion kind id name version status schema slaProperties")
        table, *others = document["schema"]
        _only(name, table, "name physicalType description dataGranularityDescription properties"
              " quality")  # fmt: skip
        draft = name.endswith(".draft.yaml")
        own = _own(name, table, _FORM_OWN if draft else _OWN)
        properties = table["properties"]
        quality = table.get("quality", ())
        if draft:
            if (
                document["status"] != "proposed"
                or own["rowForm"] != "observation"
                or "slaProperties" in document
                or others
            ):
                raise _invalid(
                    name, "must be a proposed observation with no source, retention or view"
                )
            shared = load_safe_yaml_document(schema_text("observation-row.yaml"))
            own |= _own(name, shared, _OWN - {"source"})
            properties = [*shared["properties"], *properties]
            quality = [*shared["quality"], *quality]
        columns = {one["name"]: _column(name, one) for one in properties}
        keyed = [one for one in properties if one.get("primaryKey")]
        key = tuple(one["name"] for one in sorted(keyed, key=lambda x: x["primaryKeyPosition"]))
        promises = {one["property"]: one["value"] for one in document.get("slaProperties", ())}
        checks = {one["id"]: " ".join(one["implementation"].split()) for one in quality}
        view = _view(name, others[0], columns) if others else None
        declared = Declared(
            version=int(document["version"]),
            line=" ".join(table["dataGranularityDescription"].split()),
            columns=columns,
            known=own["knownFrom"],
            lag_seconds=own["knownLagSeconds"],
            judged_by=own["judgedBy"],
            source="" if draft else own["source"],
            checks=checks,
            view=view,
            value_column=own["valueColumn"] if draft else None,
            session_date=own.get("sessionDate"),
            market_close=own["marketClose"],
        )
        kept = None if draft else promises["retention"]
        named = table["name"]
    except (DOCUMENT_ERROR, KeyError, TypeError, ValueError, AttributeError) as error:
        raise _invalid(name, f"does not read ({type(error).__name__}: {error})") from error
    if len(columns) != len(properties) or len(checks) != len(quality):
        raise _invalid(name, "names a column or a check twice")
    if draft:
        if named != name.removesuffix(".draft.yaml"):
            raise _invalid(name, "uses a table name different from the form's file")
        positions = sorted(one["primaryKeyPosition"] for one in keyed)
        if positions != list(range(1, len(key) + 1)):
            raise _invalid(name, "does not number its key once in order")
        value = declared.value_column
        if value is None or value not in columns or not columns[value].required:
            raise _invalid(name, "must name a required value column")
        day = declared.session_date
        if day is not None and (
            day not in columns or not columns[day].required or columns[day].kind != TYPES["DATE"]
        ):
            raise _invalid(name, "must name a required date column for its market session")
    if not _NAME.fullmatch(named) or named != document["id"] or len(others) > 1:
        raise _invalid(name, "is one table, named in small letters as the file's id, and one view")
    for column in (*key, declared.known, declared.judged_by):
        if column not in columns or not columns[column].required:
            raise _invalid(name, f"is named, dated or judged by {column}, which not every row has")
    if not key:
        raise _invalid(name, "has no key")
    if columns[declared.known].kind not in {TYPES["DATE"], TYPES["TIMESTAMPTZ"]}:
        raise _invalid(name, f"is known from {declared.known}, which is no day and no moment")
    if type(declared.lag_seconds) is not int or declared.lag_seconds < 0:
        raise _invalid(name, "has a lag that is no whole number of seconds of 0 or more")
    if type(declared.market_close) is not bool:
        raise _invalid(name, "says of marketClose neither true nor false")
    if declared.market_close:
        listing = columns.get("listing_id")
        if listing is None or not listing.required or listing.kind != "UUID":
            raise _invalid(name, "counts from a market's close, and no row names its listing")
        if columns[declared.known].kind != TYPES["DATE"]:
            raise _invalid(name, f"counts from the close of {declared.known}, which is no day")
    if not draft and kept != "forever":
        raise _invalid(name, f"is kept `{kept}`; the store keeps every row: say `forever`")
    if bad := sorted(word for word in checks if word in FATES or not _NAME.fullmatch(word)):
        raise _invalid(name, f"has a check named {', '.join(bad)}; name it in small letters by")
    if view is not None:
        marks, shown = view.entry["marks"], view.entry["columns"].keys()
        spans = {*view.entry["days"], marks["day"], *marks["unsaid"], *marks["hides"]}
        spans |= {*marks.get("shares", ()), *marks.get("own", ())}
        if gone := sorted(spans - shown):
            raise _invalid(
                name, f"has a view that spans or marks {', '.join(gone)}, no column of it"
            )
    bodies = tuple(column for column, said in columns.items() if said.body)
    return WorldTable(named, key, bodies=bodies, declared=declared)


def proposed(name: str) -> WorldTable:
    """Read a packaged form on demand without registering a store table or view."""
    if not _NAME.fullmatch(name):
        raise _invalid(name, "does not name a proposed observation")
    file = f"{name}.draft.yaml"
    try:
        text = schema_text(f"tables/proposed/{file}")
    except OSError as error:
        raise _invalid(file, "could not be read") from error
    return read(file, text)


def _rules() -> dict[str, list[dict[str, Any]]]:
    """Load each family's table registrations in the existing admission order."""
    groups: dict[str, list[dict[str, Any]]] = {"world": [], "results": [], "derived": []}
    schema = resources.files(__package__).joinpath("schema")
    for path in sorted(schema.iterdir(), key=lambda item: item.name):
        if path.name.startswith("admission-") and path.name.endswith(".json"):
            try:
                for group, entries in json.loads(path.read_text(encoding="utf-8")).items():
                    groups[group].extend(entries)
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
                raise DataError(
                    f"cannot read StorePort admission registrations in {path.name}",
                    code="data_layer.schema_mismatch",
                ) from error
    for group, entries in groups.items():
        entries.sort(key=lambda entry: (entry["order"], entry["table"]))
        if len({entry["table"] for entry in entries}) != len(entries):
            raise DataError(
                f"duplicate StorePort admission registration in {group}",
                code="data_layer.schema_mismatch",
            )
    return groups


def marks_of(view: Mapping[str, Any]) -> sql_known.Marks:
    """The marks of a view's columns, read from its entry in the register. `shares` names those in
    today's shares, each with the power of a later split it stands in, or with the column whose
    word says it; `own` names what tells the view's names apart."""
    own = view["marks"]
    hides, unsaid = own.get("hides", {}), own.get("unsaid", ())
    shares, keys = own.get("shares", {}), own.get("own", ())
    found = {}
    for column in view["columns"]:
        power = shares.get(column, None if "shares_today" in hides.get(column, ()) else 0)
        by_name = power if isinstance(power, dict) else {}
        found[column] = sql_known.Mark(
            column not in unsaid,
            tuple(hides.get(column, ())),
            column == own.get("day"),
            None if by_name or power is None else Fraction(power),
            column if column in keys else "",
            frozenset(keys) if column in shares else frozenset(),
            by_name,
        )
    return found


ADMISSION_RULES: Final = _rules()
"""The registrations of catalog.sql's tables, by schema, in their admission order."""
WORLD: Final[dict[str, WorldTable]] = {
    rule["table"]: WorldTable(
        rule["table"],
        tuple(rule["key"]),
        tuple(rule.get("valid", ())),
        rule.get("marketed", True),
        rule.get("timed", False),
        rule.get("part"),
        tuple(rule.get("bodies", ())),
    )
    for rule in ADMISSION_RULES["world"]
}
"""Each world table by its name: what its admission, its reads and its backup ask, and no row does.
Built once here, and again only by `declare`."""
SURFACE: Final[dict[str, Any]] = json.loads(schema_text("surface.json"))
"""The register of what a statement may read, by its three parts, `market`, `sources` (what the
person's own sources brought) and `history`: each view
with a line, its columns with a line each, the names it is also asked for by (`also`), the columns
its span begins and ends by (`days`), what its columns carry into a table (`marks`) and questions
put to it with their statements (`asks`). A declared table's view stands beside the market's."""
MARKS: Final = {
    name: marks_of(view) for part in ("market", "sources") for name, view in SURFACE[part].items()
}
"""Each column of a market view as the register marks it, by the view: known by the close of its
row's day unless it stands under `unsaid`, with what misleads in it."""
VIEWS: Final[Mapping[str, dict[str, Any]]] = ChainMap(
    SURFACE["history"], SURFACE["sources"], SURFACE["market"]
)
"""Every registered view by its name, the market's first."""


FACTOR: Final = "factor"
"""The view of a workspace's factor values, in the register while a workspace's stand in the
session (`factor_view.lay`)."""


def _written() -> frozenset[str]:
    """The names of the tables, views and macros the package's own SQL makes."""
    schema = resources.files(__package__).joinpath("schema")
    files = (path for path in schema.iterdir() if path.name.endswith(".sql"))
    return frozenset(
        name for path in files for name in _MADE.findall(path.read_text(encoding="utf-8"))
    )


_SQL_NAMES: Final = _written()


def _taken() -> tuple[set[str], set[str]]:
    """The names a table or a view has already, and the words of `data show`."""
    words = {word for view in VIEWS.values() for word in view.get("also", ())}
    made = _SQL_NAMES | {one for table in WORLD for one in names(table)}
    return set(made), words | VIEWS.keys() | {FACTOR}


def names(table: str) -> tuple[str, ...]:
    """The names a declared table takes besides its view's."""
    return table, *(f"{table}_{one}" for one in ("asof", "versions", "latest", "known"))


def declare(name: str, text: str) -> WorldTable:
    """Add the table a file declares to WORLD and its view to the register. Refused as `read`
    refuses it, and as `data_layer.declaration_name_taken` when a table, a view or a word of
    `data show` has one of its names already."""
    table = read(name, text)
    if table.declared is not None and table.declared.value_column is not None:
        raise _invalid(name, "is a proposed form and has no admitted source")
    view = table.declared.view if table.declared else None
    own = {*names(table.name), *((view.name,) if view else ())}
    made, words = _taken()
    also = words.intersection(view.entry["also"] if view else ())
    if taken := sorted((own & (made | words)) | also):
        raise DataError(
            f"the table declared in {name} takes a name that is in use ({', '.join(taken)});"
            " give it another",
            code="data_layer.declaration_name_taken",
        )
    WORLD[table.name] = table
    if view is not None:
        SURFACE["market"][view.name] = view.entry
        MARKS[view.name] = marks_of(view.entry)
    return table


def declared_views() -> dict[str, View]:
    """The registered view of each declared table that has one, by the table."""
    return {
        name: table.declared.view
        for name, table in WORLD.items()
        if table.declared is not None and table.declared.view is not None
    }


def _shipped() -> None:
    """Declare every table this version ships."""
    folder = resources.files(__package__).joinpath("schema", "tables")
    for path in sorted(folder.iterdir(), key=lambda item: item.name):
        if path.name.endswith(".yaml"):
            declare(path.name, path.read_text(encoding="utf-8"))


_shipped()


def registered(connection: Any, *, attached: bool = False) -> dict[str, Registered]:
    """Each world table's lineage and newest version, from the log's own connection or a reader's
    already attached one."""
    schema = "log." if attached else ""
    read = connection.execute(
        "SELECT json_group_object(name, json_array(identity, version)) FROM ("
        "SELECT n.name, CAST(n.definition_id AS VARCHAR) AS identity,"
        " max(coalesce(CAST(json_extract(v.spec, '$.version') AS INTEGER), 1)) AS version"
        f" FROM {schema}definition_name n"
        f" JOIN {schema}definition_version v ON v.definition_id = n.definition_id"
        " WHERE n.family = 'world_table' GROUP BY n.name, n.definition_id) held"
    )
    (found,) = storage.first(read) if attached else read.fetchone()
    return {name: Registered(*at) for name, at in json.loads(found or "{}").items()}


def creation(table: WorldTable) -> str:
    """The statement that makes a declared table in the catalog."""
    assert table.declared is not None
    own = [
        f"{name} {column.kind}{' NOT NULL' if column.required else ''}"
        for name, column in table.declared.columns.items()
    ]
    written = [f"{name} {kind} NOT NULL" for name, kind in WRITTEN.items()]
    target = f"lake.world.{table.name}"
    return f"CREATE TABLE {target} ({', '.join(own + written)})"


def _mismatch(table: str, why: str) -> DataError:
    return DataError(
        f"the declared table {table} {why}. A table that holds rows only gains columns a row may"
        " lack, under a higher version: restore what its file said, or declare a new table.",
        code="data_layer.declaration_changed",
    )


def added(table: WorldTable, held: Mapping[str, tuple[str, bool]], version: int) -> dict[str, str]:
    """The columns the file declares and the catalog's table lacks, by type. A table of a later
    version than the file's belongs to a newer product: nothing is added to it. Refused as
    `data_layer.declaration_changed` when a column's type or need changed, when one is gone, and
    when one every row must have was added."""
    declared = table.declared
    assert declared is not None
    own = {name: column for name, column in held.items() if name not in WRITTEN}
    moved = sorted(
        name
        for name, (kind, required) in own.items()
        if (said := declared.columns.get(name)) is not None
        and (said.kind, said.required) != (kind, required)
    )
    gone = [] if version > declared.version else sorted(own.keys() - declared.columns.keys())
    if moved or gone:
        told = [f"changed {name}" for name in moved] + [f"lost {name}" for name in gone]
        raise _mismatch(table.name, " and ".join(told))
    lacking = {name: column.kind for name, column in declared.columns.items() if name not in own}
    if needed := sorted(name for name in lacking if declared.columns[name].required):
        raise _mismatch(table.name, f"gained {', '.join(needed)}, which every row must have")
    return lacking


def raised(table: WorldTable, held: Mapping[str, Any]) -> bool:
    """Whether the file's shape is a new version of the one the log holds. Refused as
    `data_layer.declaration_changed` when what judges, dates or names its rows changed, and when
    the shape moved under the same version."""
    assert table.declared is not None
    shape, version = table.declared.shape(table.key), held["version"]
    if shape == held or version > table.declared.version:
        return False
    free = {"version", "columns", "checks"}
    if moved := sorted(
        name for name in shape if name not in free and shape[name] != held.get(name)
    ):
        raise _mismatch(table.name, f"changed its {', '.join(moved)}")
    kept = {name: said for name, said in shape["columns"].items() if name in held["columns"]}
    if kept != held["columns"]:
        raise _mismatch(table.name, "changed or lost a column")
    if version == table.declared.version:
        raise _mismatch(table.name, f"changed under version {version}")
    return True


def current_rows(table: str) -> str:
    """A world table's current versions, as a subquery: those not withdrawn and not replaced."""
    return (
        f"(SELECT * FROM lake.world.{table} x WHERE NOT x.retracted AND NOT EXISTS (SELECT 1"
        f" FROM lake.world.superseded s WHERE s.table_id = world_table_id('{table}')"
        " AND s.version_id = x.version_id))"
    )


MARKETS: Final = (
    # a listing that changed market has no market for a date before the change
    "SELECT listing_id, any_value(market_id) AS market_id FROM lake.world.listing"
    " WHERE NOT retracted GROUP BY listing_id HAVING count(DISTINCT market_id) = 1"
)
"""The one market each listing has been on."""


def first_close(row: str, day: str, *, markets: str = "", sessions: str = "") -> str:
    """The joins that give `row`, which names its listing, the first session on or after `day` in
    that listing's own market as `a`; the relations may be ones held already."""
    return (
        f" LEFT JOIN {markets or f'({MARKETS})'} l ON l.listing_id = {row}.listing_id"
        f" ASOF LEFT JOIN {sessions or current_rows('session')} a"
        f" ON a.market_id = l.market_id AND {day} <= a.session_date"
    )


def views(
    known: Mapping[str, Registered],
    held: Mapping[str, Mapping[str, tuple[str, bool]]],
) -> Iterator[str]:
    """The statements that bind each declared table in a session: `<table>_asof(cutoff)`,
    `<table>_versions` and `<table>_latest`. `held` is the catalog's columns by table. A table the
    catalog does not hold yet answers empty, so a view that joins it reads as it did before. The
    table's id is written into each, so a session that has not been told of a table shows none of
    its rows, never the replaced beside the current."""
    for name, table in WORLD.items():
        if table.declared is None:
            continue
        columns = {
            **{column: said.kind for column, said in table.declared.columns.items()},
            **WRITTEN,
        }
        standing = held.get(name)
        if standing is None or name not in known:
            nothing = ", ".join(f"NULL::{kind} AS {column}" for column, kind in columns.items())
            rows, replaced = f"(SELECT {nothing} WHERE false)", "NULL"
        else:
            added(table, standing, known[name].version)
            said = ", ".join(
                column if column in standing else f"NULL::{kind} AS {column}"
                for column, kind in columns.items()
            )
            rows = f"(SELECT {said} FROM lake.world.{name})"
            replaced = f"'{known[name].identity}'"
        gone = f"SELECT version_id FROM lake.world.superseded WHERE table_id = {replaced}"
        yield (
            f"CREATE OR REPLACE MACRO {name}_asof(cutoff_us) AS TABLE SELECT r.* FROM {rows} r"
            f" ANTI JOIN ({gone} AND superseded_asof <= make_timestamptz(cutoff_us)) s"
            " ON s.version_id = r.version_id"
            " WHERE r.known_asof <= make_timestamptz(cutoff_us) AND NOT r.retracted"
        )
        yield (
            f"CREATE OR REPLACE VIEW {name}_versions AS SELECT r.*, s.superseded_asof AS visible_to"
            f" FROM {rows} r LEFT JOIN lake.world.superseded s"
            f" ON s.table_id = {replaced} AND s.version_id = r.version_id"
        )
        yield (
            f"CREATE OR REPLACE VIEW {name}_latest AS SELECT r.* FROM {rows} r"
            f" ANTI JOIN ({gone}) s ON s.version_id = r.version_id WHERE NOT r.retracted"
        )


def market_views() -> Iterator[str]:
    """After `views` and the market's own: of each declared table `<table>_known`, every version
    with the first session that knew it, and its registered view. That session is of the row's own
    market where the table counts from its listing's close; else, and where the listing's market is
    not known, of the market a listing naming none is of."""
    for table in WORLD.values():
        if table.declared is None:
            continue
        view = table.declared.view
        day, closes = f"r.{table.declared.known}", ""
        own, of = f"CAST({day} AS TIMESTAMPTZ)", "''"
        if table.declared.market_close:
            own, closes = "a.close_utc", first_close("r", day)
            of = "coalesce(CAST(l.market_id AS VARCHAR), '')"
        own += f" + to_seconds({table.declared.lag_seconds})"
        yield (
            f"CREATE OR REPLACE VIEW {table.name}_known AS SELECT r.*,"
            f" c.session_date AS {KNOWN_DAY}, r.known_asof > {own} AS corrected"
            f" FROM (SELECT * FROM {table.name}_versions WHERE NOT retracted) r{closes}"
            f" ASOF LEFT JOIN market_close c ON coalesce(CAST(c.market_id AS VARCHAR), '') = {of}"
            " AND c.closed_at >= r.known_asof"
        )
        if view is not None:  # its columns by name, in the register's order, as its marks are read
            plain = f"SELECT * FROM {table.name}_known WHERE visible_to IS NULL"
            yield (
                f"CREATE OR REPLACE VIEW {view.name} AS SELECT {', '.join(view.entry['columns'])}"
                f" FROM ({view.statement or plain})"
            )
