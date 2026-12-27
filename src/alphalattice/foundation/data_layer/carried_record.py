"""A workspace's record inside a backup: events of the machine's log as they stand there, each with
its text, so a computer that never saw the workspace knows what was tried in it and when.

`CARRIED` alone says which events: a kind more is one line of it. They are kept by the month each
was recorded, so a day adds that day's. The first Host that opens a restored workspace writes them
through the log's own write, as a replay does: an event keeps its id, its times and its text, takes
the next place in this log, and follows its cause where the log has it. An id one machine's log gave
a name is this machine's own here, and so is what is worked out of such an id: a recipe's key."""

from __future__ import annotations

import json
import shutil
import sqlite3
from base64 import b64decode, b64encode
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final, NamedTuple, TypedDict

import pyarrow as pa
import pyarrow.compute as pc
from pyarrow import parquet

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import project
from alphalattice.foundation.data_layer.chain import ENVELOPE, canonical
from alphalattice.foundation.data_layer.history_file_results import YEAR_OPENED, YEAR_SHOWN
from alphalattice.foundation.data_layer.history_file_tries import METHOD
from alphalattice.foundation.data_layer.history_runtime import holding, opened_log
from alphalattice.foundation.data_layer.log import (
    HostLog,
    define_in,
    read_committed_log,
    uuid7,
)

_EPOCH: Final = datetime.fromtimestamp(0, UTC)
FORMAT: Final = "alphalattice.record.v1"
"""The form of the rows in a backup; a product that does not know a form refuses it by name."""
TABLE: Final = "event"
FOLDER: Final = Path("held-state") / "record"
"""Where a restore leaves the events for the Host that opens the workspace first (`admit`)."""
_ADMITTED: Final = FOLDER.with_name(FOLDER.name + "-admitted")
"""The same folder once the log has the events, while it is being removed."""
BROUGHT: Final = "record.brought"
"""The kind that marks what a restore brought to this log: the events from its `first_seq` to
itself. It is this log's own, so no backup carries it."""
_BROUGHT_DEFINITION: Final = (
    "A backup's record was brought to this log: the events from its first place to this one.",
    {
        "work": False,
        "subject": None,
        "required": ["first_seq"],
        "text": "none",
        "durable": False,
    },
)
_TRIES: Final = "(SELECT trial_id FROM file_try)"
_IDEAS: Final = "(SELECT hypothesis_id FROM idea)"
_ARTIFACTS: Final = (
    f"(SELECT artifact_id FROM artifact WHERE trial_id IN {_TRIES}"
    " AND storage IN ('none', 'inline'))"  # a body elsewhere is not carried
)
_PREDICTIONS: Final = f"(SELECT prediction_id FROM prediction WHERE trial_id IN {_TRIES})"
_GOALS: Final = "(SELECT goal_id FROM hypothesis JOIN idea USING (hypothesis_id))"
CARRIED: Final[Mapping[str, str]] = {
    "definition.registered": "e.seq IN (SELECT seq FROM defined)",
    "goal.set": f"e.subject_id IN {_GOALS}",
    "goal.closed": f"e.subject_id IN {_GOALS}",
    "selection.made": "e.subject_id IN (SELECT selection_id FROM file_try)",
    "recipe.defined": (
        "e.subject_id IN (SELECT recipe_id FROM recipe JOIN file_try USING (recipe_key))"
    ),
    "hypothesis.stated": f"e.subject_id IN {_IDEAS}",
    "trial.registered": f"e.subject_id IN {_TRIES}",
    "trial": f"e.subject_id IN {_TRIES}",
    "artifact.produced": f"e.subject_id IN {_ARTIFACTS}",
    "result.recorded": f"e.subject_id IN {_ARTIFACTS}",
    "prediction.registered": f"e.subject_id IN {_PREDICTIONS}",
    "outcome.observed": f"e.subject_id IN {_PREDICTIONS}",
    "prediction.scored": f"e.subject_id IN {_PREDICTIONS}",
    YEAR_OPENED: f"e.subject_id IN {_TRIES}",
    YEAR_SHOWN: f"e.subject_id IN {_TRIES}",
}
"""The kinds of event a backup carries, and which of each: what a kept verdict is worked out from
and read with, that is the tries of the workspace's own files, each with its idea, its goal, the
chance it was given and what it came to, and the definitions those name."""
_CHOSEN: Final = f"""
WITH file_try AS (
  SELECT t.trial_id, t.hypothesis_id, t.selection_id, t.recipe_key, s.universe_id FROM trial t
  JOIN selection s USING (selection_id) JOIN recipe r USING (recipe_key)
  JOIN definition_name n ON n.definition_id = r.method_id AND n.family = 'method'
  WHERE s.workspace_id = :workspace AND n.name = '{METHOD}'
), idea AS (
  SELECT hypothesis_id FROM file_try WHERE hypothesis_id IS NOT NULL
  UNION SELECT subject_id FROM event WHERE type = 'hypothesis.stated'
  AND json_extract(attrs, '$.trial_id') IN {_TRIES}
), named (family, name) AS (
  SELECT 'method', '{METHOD}'
  UNION SELECT 'event_type', value FROM json_each(:types)
  UNION SELECT l.family, l.name FROM definition_lineage l WHERE l.definition_id IN (
    SELECT universe_id FROM file_try
    UNION SELECT type_id FROM artifact WHERE artifact_id IN {_ARTIFACTS}
    UNION SELECT metric_id FROM measure WHERE artifact_id IN {_ARTIFACTS}
    UNION SELECT score_metric_id FROM prediction WHERE prediction_id IN {_PREDICTIONS})
), defined AS (
  SELECT v.registered_seq AS seq FROM definition_version v JOIN definition_lineage l
  USING (definition_id) WHERE l.family = 'universe' AND instr(l.name, :workspace || '/filings/') = 1
  OR l.family = 'filing_price_receipt' AND instr(l.name, :workspace || '/') = 1
  OR (l.family, l.name) IN (SELECT family, name FROM named)
  AND (l.family <> 'universe' OR v.version = 1)
)
SELECT e.*, x.text, b.body, c.event_id AS cause, (SELECT u.name FROM definition_lineage u
  WHERE e.type = 'recipe.defined' AND u.family = 'universe'
  AND u.definition_id = json_extract(e.attrs, '$.params.universe')) AS universe
FROM event e LEFT JOIN event_text x USING (seq) LEFT JOIN event c ON c.seq = e.cause_seq
LEFT JOIN artifact_body b ON e.type = 'artifact.produced' AND b.artifact_id = e.subject_id
WHERE {" OR ".join(f"e.type = '{kind}' AND {which}" for kind, which in CARRIED.items())}
ORDER BY e.seq
"""
"""A list is named by its first version, since its own store registers the later ones; the public
filings that say who was on a list, and the receipts of its past members' prices, are the
workspace's in every version."""
_COLUMNS: Final = (
    *(column for column in ENVELOPE if column != "cause_seq"),
    "text",
    "body",
    "cause",
    "universe",
)
_SCHEMA: Final = pa.schema([("seq", pa.int64()), ("event", pa.string())])
"""An event a row: its place in the log it comes from, and the whole of it as one document."""
_CONTENT: Final = tuple(one for one in ENVELOPE if one not in {"seq", "cause_seq", "attrs"})
"""What an event says beside its attributes, whichever log it stands on."""


class Record(TypedDict):
    """What a backup holds of a workspace's record: the form of its rows, and how many."""

    format: str
    events: int


class _Written(NamedTuple):
    """One event as this log writes it."""

    row: dict[str, Any]
    text: str | None
    body: bytes | None
    cause: str | None


@contextmanager
def _log(root: Path) -> Iterator[sqlite3.Connection | None]:
    """The log of `root`: the open Host's with its batch, else as it is on the disk."""
    held = holding()
    if held is not None and held._root.resolve() == root.resolve():
        with held.reading() as con:
            yield con
    elif (root / "machine" / "log.sqlite").is_file():
        with read_committed_log(root) as con:
            yield con
    else:
        yield None


def read(root: Path, workspace_id: str) -> tuple[Record, list[tuple[str, pa.Table]]] | None:
    """What a backup keeps of the workspace's record on the log of `root`: the events, by the
    month each was recorded, each month in the order they were written; None where there are
    none."""
    months: dict[str, list[dict[str, Any]]] = {}
    with _log(root) as con:
        if con is None:
            return None
        found = con.execute(
            _CHOSEN, {"workspace": workspace_id, "types": json.dumps([YEAR_OPENED, YEAR_SHOWN])}
        )
        names = [column[0] for column in found.description]
        for values in found:
            row = dict(zip(names, values, strict=True))
            at = _EPOCH + timedelta(microseconds=row["recorded_us"])
            months.setdefault(f"{at:%Y-%m}", []).append({one: row[one] for one in _COLUMNS})
    if not any(_own(row, workspace_id) for rows in months.values() for row in rows):
        return None
    record = Record(format=FORMAT, events=sum(map(len, months.values())))
    return record, [
        (month, pa.Table.from_pylist([_kept(row) for row in rows], schema=_SCHEMA))
        for month, rows in sorted(months.items())
    ]


def _kept(row: Mapping[str, Any]) -> dict[str, Any]:
    body = None if row["body"] is None else b64encode(row["body"]).decode("ascii")
    return {"seq": row["seq"], "event": canonical({**row, "body": body}).decode()}


def _own(row: Mapping[str, Any], workspace_id: str) -> bool:
    """Whether the workspace itself was there: a try, or a filing or receipt of its own lists,
    and not a definition any log has."""
    if row["type"] != "definition.registered":
        return True
    return str(json.loads(row["attrs"]).get("name")).startswith(f"{workspace_id}/")


def known_form(form: str) -> None:
    """Refuse by name rows in a form this product does not know."""
    if form != FORMAT:
        raise _newer(f"the backup keeps its record as {form}")


def _newer(what: str) -> DataError:
    return DataError(
        f"{what}, which this product does not know; restore it with the newer product that wrote"
        " it",
        code="data_layer.backup_record_newer",
    )


def _left(folder: Path) -> list[dict[str, Any]]:
    """The events a restore left in `folder`, in the order they were written; one of a kind this
    product does not carry is refused by name."""
    tables = [parquet.read_table(path) for path in sorted((folder / TABLE).iterdir())]
    kept = pa.concat_tables(tables).sort_by("seq").column("event").combine_chunks()
    documents = pc.binary_join(pa.ListArray.from_arrays([0, len(kept)], kept), ",")[0].as_py()
    rows: list[dict[str, Any]] = json.loads(f"[{documents}]")
    if unknown := sorted({row["type"] for row in rows} - CARRIED.keys()):
        raise _newer(f"the backup's record has events of the kind {', '.join(unknown)}")
    return rows


def without_cause(folder: Path) -> list[str]:
    """The events left in `folder` whose cause no backup carries, by id: they are written without
    it."""
    rows = _left(folder)
    held = {row["event_id"] for row in rows}
    return [row["event_id"] for row in rows if row["cause"] and row["cause"] not in held]


def refuse_unfit(folder: Path, root: Path) -> None:
    """Refuse by name, before a restored workspace stands, events the log of `root` holds with
    another content; a root that holds no log yet refuses none, nor does a folder no restore
    left."""
    if not folder.is_dir():
        return
    with _log(root) as con:
        if con is not None:
            _to_write(con, _left(folder))


class _Here:
    """What the names and keys of another log are on this one, for the events of one backup."""

    def __init__(self, con: sqlite3.Connection) -> None:
        """Start from what this log holds."""
        self.con = con
        self.made: dict[tuple[str, str], str] = {}
        """The names these events register, each with the id it keeps."""
        self.now: dict[str, str] = {}
        """A recipe's key and a selection's id there, by what each is here."""

    def lineage(self, family: str, name: str) -> str | None:
        """A name's id here, or the one these events give it."""
        return project.lineage(self.con, family, name) or self.made.get((family, name))

    def attrs(self, row: Mapping[str, Any]) -> dict[str, Any]:
        """An event's attributes with this log's ids. A name this log lacks keeps its id."""
        attrs: dict[str, Any] = json.loads(row["attrs"])
        minted = [tuple(one) for one in attrs.pop("definition_ids", ())]
        named = project.definition_names(row["type"], row["phase"], row["node"], attrs, row["text"])
        # a name an event not carried saw first there, or one written before events kept ids
        minted += [(*one, uuid7()) for one in named if one not in {held[:2] for held in minted}]
        lacking = [one for one in minted if self.lineage(*one[:2]) is None]
        self.made |= {(family, name): identity for family, name, identity in lacking}
        if row["universe"] is not None:
            attrs["params"]["universe"] = self.lineage("universe", row["universe"])
        for key in ("recipe_key", "selection_id"):
            if key in attrs:
                attrs[key] = self.now.get(attrs[key], attrs[key])
        if row["type"] == "recipe.defined":
            there, method = attrs["recipe_key"], self.lineage("method", attrs["method"])
            assert method is not None  # these events define it
            own = project.recipe_key(method, attrs["method_version"], attrs["params"])
            attrs["recipe_key"] = self.now[there] = own
        return attrs | ({"definition_ids": lacking} if lacking else {})

    def stands(self, row: Mapping[str, Any], attrs: Mapping[str, Any]) -> bool:
        """Whether this log has what the event says: the event itself, or the same definition,
        recipe or selection, which stands once whoever wrote it. Refused by name where it has
        another content."""
        found = self.con.execute(
            f"SELECT attrs, {', '.join(_CONTENT)} FROM event WHERE event_id = ?", (row["event_id"],)
        ).fetchone()
        if found is not None:
            said, *content = found
            if _plain(json.loads(said)) != _plain(attrs) or content != [
                row[one] for one in _CONTENT
            ]:
                raise _conflict(f"{row['type']} {row['event_id']}")
            return True
        if row["type"] == "definition.registered":
            return self._defined(row, attrs)
        if row["type"] == "recipe.defined":
            same = "SELECT 1 FROM recipe WHERE recipe_key = ?"
            return self.con.execute(same, (attrs["recipe_key"],)).fetchone() is not None
        if row["type"] == "selection.made" and self._universe_here(attrs):
            window = project.window(self.con, row["workspace_id"], attrs)
            if (one := self.con.execute(project.SAME_WINDOW, window).fetchone()) is not None:
                self.now[row["subject_id"]] = str(one[0])
                return True
        return False

    def _universe_here(self, attrs: Mapping[str, Any]) -> bool:
        name = attrs.get("universe")
        return name is None or project.lineage(self.con, "universe", name) is not None

    def _defined(self, row: Mapping[str, Any], attrs: Mapping[str, Any]) -> bool:
        key = (attrs["family"], attrs["name"], attrs["version"])
        held = self.con.execute(
            "SELECT spec FROM definition WHERE family = ? AND name = ? AND version = ?", key
        ).fetchone()
        if held is None:
            return False
        spec = json.loads(row["text"]).get("spec", {})
        own = "/" not in key[1] and key[0] == "universe"  # a list's name alone is what is used
        if not own and json.loads(held[0]) != spec:
            raise _conflict(f"{key[0]} {key[1]} v{key[2]}")
        return True


def _plain(attrs: Mapping[str, Any]) -> dict[str, Any]:
    """An event's attributes but the ids one log gave the names it saw first."""
    return {key: value for key, value in attrs.items() if key != "definition_ids"}


def _conflict(what: str) -> DataError:
    return DataError(
        f"this data root holds {what} with another content than the backup; restore the workspace"
        " on a data root of its own",
        code="data_layer.backup_record_conflict",
    )


def _to_write(con: sqlite3.Connection, rows: Iterable[Mapping[str, Any]]) -> list[_Written]:
    """The events this log lacks, as it writes them; nothing is written here."""
    here, lacking = _Here(con), []
    for row in rows:
        attrs = here.attrs(row)
        if not here.stands(row, attrs):
            event = {one: row[one] for one in _CONTENT} | {"attrs": canonical(attrs).decode()}
            body = None if row["body"] is None else b64decode(row["body"], validate=True)
            lacking.append(_Written(event, row["text"], body, row["cause"]))
    return lacking


def admit(workspace: Path) -> int | None:
    """A Host's open: write to its log the events a restore left in the workspace's folder, all of
    them or none. Those it holds are left alone, so an open cut short is finished by the next one.
    Returns the events written; None where a restore left none."""
    if (done := workspace / _ADMITTED).is_dir():  # an open that ended before the folder was gone
        shutil.rmtree(done)
    opened, folder = opened_log(), workspace / FOLDER
    if opened is None or not folder.is_dir():
        return None
    log, rows = opened[0], _left(folder)
    with log.unit(durable=True) as con:
        lacking, first = _to_write(con, rows), None
        places = _places(con, [one.cause for one in lacking if one.cause is not None])
        for one in lacking:
            row = one.row | {"cause_seq": places.get(one.cause)}
            place = places[one.row["event_id"]] = log.carry(row, one.text, one.body)
            first = first or place
        if first is not None:
            define_in(log, con, "event_type", BROUGHT, *_BROUGHT_DEFINITION, workspace=opened[1])
            log.record(BROUGHT, attrs={"first_seq": first}, workspace=opened[1])
    folder.rename(done)
    shutil.rmtree(done)
    return len(lacking)


def begun_elsewhere(log: HostLog, trial: str) -> bool:
    """Whether a restore brought the start of `trial` to this log. The files the log it was started
    on had tried by then are not known here, so its bar cannot be counted again."""
    return bool(
        log.read(
            "SELECT 1 FROM event s JOIN event m ON m.type = ?"
            " AND s.seq BETWEEN json_extract(m.attrs, '$.first_seq') AND m.seq"
            " WHERE s.type = 'trial' AND s.subject_id = ? AND s.phase = 'started'",
            (BROUGHT, trial),
        )
    )


def _places(con: sqlite3.Connection, causes: list[str]) -> dict[str | None, int]:
    """The place in this log of each cause it holds."""
    asked = "SELECT event_id, seq FROM event WHERE event_id IN (SELECT value FROM json_each(?))"
    return dict(con.execute(asked, (json.dumps(causes),)))
