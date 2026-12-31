"""A workspace's record inside a backup: events of the machine's log as they stand there, each with
its text, so a computer that never saw the workspace has every question, idea, try, forecast,
conclusion, lesson and direction of it, each with its own id and day.

Every kind of event is in `CARRIED`, with which of them, or in `LEFT_OUT`, with why. They are kept
by the month each was recorded, so a day adds that day's. The first Host that opens a restored
workspace writes them through the log's own write, as a replay does: an event keeps its id, its
times and its text, takes the next place in this log, and follows its cause where the log has it. An
id one machine's log gave a name is this machine's own here, and so is what is worked out of such an
id, a recipe's key, and what names an event by its place."""

from __future__ import annotations

import json
import shutil
import sqlite3
from base64 import b64decode, b64encode
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final, NamedTuple, TypedDict

import pyarrow as pa
import pyarrow.compute as pc
from pyarrow import parquet

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import goal_record, project, scripts
from alphalattice.foundation.data_layer.chain import ENVELOPE, canonical, told_of_a_row
from alphalattice.foundation.data_layer.history_file_results import YEAR_OPENED, YEAR_SHOWN
from alphalattice.foundation.data_layer.history_file_tries import (
    BACKUP_START_COUNT,
    METHOD,
    SET_ENDED,
    SET_ENTERED,
    STARTS,
    TOLD,
    TRIES_TOLD,
    tell_tries_in,
)
from alphalattice.foundation.data_layer.history_forward_record import BOOK
from alphalattice.foundation.data_layer.history_runtime import held, holding
from alphalattice.foundation.data_layer.history_work_facts import SENTENCE_GIVEN
from alphalattice.foundation.data_layer.list_updates import AUDIT, audit_says
from alphalattice.foundation.data_layer.log import (
    HostLog,
    define_in,
    read_committed_log,
    uuid7,
)
from alphalattice.foundation.data_layer.root import DATA_ROOT_RESTORED
from alphalattice.kernel.files import resolved_path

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
_HERE: Final = "+e.workspace_id = :workspace"
_ARTIFACTS: Final = "(SELECT artifact_id FROM kept_artifact)"
CARRIED: Final[Mapping[str, str]] = {
    "definition.registered": "e.seq IN (SELECT seq FROM defined)",
    "goal.set": _HERE,
    **dict.fromkeys(goal_record.EVENTS, _HERE),
    SENTENCE_GIVEN: _HERE,
    "goal.closed": _HERE,
    "selection.made": "e.subject_id IN (SELECT selection_id FROM used)",
    "recipe.defined": (
        "e.subject_id IN (SELECT recipe_id FROM recipe WHERE recipe_key IN"
        " (SELECT recipe_key FROM used))"
    ),
    "hypothesis.stated": _HERE,
    "hypothesis.standing_changed": _HERE,
    "trial.registered": _HERE,
    "trial": _HERE,
    "trial.kept": _HERE,
    scripts.COMPARED: _HERE,
    "artifact.produced": f"e.subject_id IN {_ARTIFACTS}",
    "artifact.collected": f"e.subject_id IN {_ARTIFACTS}",
    "result.recorded": f"e.subject_id IN {_ARTIFACTS}",
    "prediction.registered": _HERE,
    "outcome.observed": _HERE,
    "prediction.scored": _HERE,
    "review.published": _HERE,
    "day.concluded": _HERE,
    "outcome.looked": _HERE,
    "pair.looked": _HERE,
    YEAR_OPENED: _HERE,
    YEAR_SHOWN: _HERE,
    SET_ENTERED: _HERE,
    TRIES_TOLD: _HERE,
    SET_ENDED: _HERE,
    "strategy_days.exported": _HERE,
    "protected_validation.claimed": _HERE,
    "conclusion.drawn": _HERE,
    "review.completed": _HERE,
    "experience.recorded": _HERE,
    "lesson.recorded": _HERE,
    "lesson.found": _HERE,
    "tag.added": _HERE,
    "tag.removed": _HERE,
    "proposal.made": _HERE,
    "decision.made": _HERE,
    "feedback.given": _HERE,
    "direction.kept": _HERE,
    "direction.taken_back": _HERE,
    "direction.handed": _HERE,
    "direction.answered": _HERE,
    "limits.set": _HERE,
    "limits.opened_again": _HERE,
    "work.judged": _HERE,
    "work.word_told": _HERE,
    "person.question": _HERE,
    "workbench.opened": _HERE,
    "work.sent_on": _HERE,
    "sector.taken": _HERE,
    "sector.answered": _HERE,
    "sector.deferred": _HERE,
    "sector.joined": _HERE,
    "prices.basis": _HERE,
    "listing_workbook.read": _HERE,
    "agent.activity": f"{_HERE} AND e.event_id IN (SELECT id FROM cited)",
    "maintenance.admitted": _HERE,
    "maintenance.moved": _HERE,
    "maintenance.settled": _HERE,
    "maintenance.noted": _HERE,
    "action_audit.received": _HERE,
    "data_update.received": _HERE,
    "feature.built": _HERE,
    "feature.parts_ended": _HERE,
    "remediation.failed": _HERE,
    "listing.set_aside": _HERE,
    "listing.taken_back": _HERE,
    "listing.withdrawn": _HERE,
    "listing.set_aside_again": _HERE,
    "input_question.asked": _HERE,
    "input_question.moved": _HERE,
    "input_question.decided": _HERE,
    "input_source.put_off": _HERE,
    "input_source.tried_again": _HERE,
    "input.admitted": _HERE,
    "input_candidate.bound": _HERE,
    "input_grant.given": _HERE,
    "input_grant.taken_back": _HERE,
    "feature_panel.built": _HERE,
    "list_work.begun": _HERE,
    "list_work.taken_over": _HERE,
    "list_work.tried": _HERE,
    "list_work.told": _HERE,
    "list_work.written": _HERE,
    "list_work.moved": _HERE,
    "list_work.carried": _HERE,
    "list_work.tried_again": _HERE,
    "list_work.went": _HERE,
    "list_work.completed": _HERE,
    "list_work.put_off": _HERE,
    "list_work.put_off_ended": _HERE,
    "list_source.read": _HERE,
    "list_waiting.kept": _HERE,
    "list_waiting.ended": _HERE,
    "list_change.proposed": _HERE,
    "list_change.approved": _HERE,
    "list_change.going": _HERE,
    "list_change.in_force": _HERE,
    "foundation_rebuild.required": _HERE,
    "foundation_rebuild.began": _HERE,
    "foundation_rebuild.fulfilled": _HERE,
    "foundation_rebuild.blocked": _HERE,
    "company_audit.sealed": _HERE,
    "company_audit.bound": _HERE,
    "company_fetch.answered": _HERE,
    "remedy.executed": _HERE,
    "record.forgotten": (
        "EXISTS (SELECT 1 FROM event f"
        " WHERE f.seq = json_extract(e.attrs, '$.seq') AND f.workspace_id = :workspace)"
    ),
}
"""The kinds of event a backup carries, and which of each. Whole for the workspace, but for what
stands on the log for other uses too: of the recipes, selections, artifacts and definitions those a
try, a lesson or a mark names, with the figures alone that are of a try's selection, as the market's
condition then; of what an agent reported what a lesson cites; and of what was let go the texts of
events that are carried (`_named`)."""
_TASKS: Final = "a backup holds each Task as it stands, and a restore writes it back from there"
_TOLD: Final = "it tells how the product ran, not what was found"
_DATA: Final = "the backup holds the data itself, with the day each of it became known"
_BODIES: Final = "it says where a body lies on this computer; the backup holds its files by path"
_ROADS: Final = "a run waits and goes on where its Host holds it; what it came to is in the record"
_OWN: Final = "it is of this computer's store"
_PANEL: Final = "no backup keeps a Panel: after a restore none is in use until one is built again"
_UNWRITTEN: Final = "no release writes one"
LEFT_OUT: Final[Mapping[str, str]] = {
    DATA_ROOT_RESTORED: "it marks the backup boundary of the source machine's whole log",
    **dict.fromkeys(
        (
            "feature_panel.activated",
            "feature_panel.published",
            "feature_panel.moved",
            "feature_panel.files_checked",
        ),
        _PANEL,
    ),
    **dict.fromkeys(
        (
            "task.requested",
            "task",
            "step.completed",
            "wait.started",
            "wait.resolved",
            "task.saved",
            "work_item.saved",
            "task.noted",
            "execution.started",
            "stage.verified",
            "command.accepted",
            "command.resolved",
            "task.telemetry",
            "task.transition",
        ),
        _TASKS,
    ),
    **dict.fromkeys(
        (
            "agent.turn",
            "model.call",
            "tool.call",
            "gen_ai.retrieval",
            "host.request",
            "worker.call",
            "product.operation",
            "cli.call",
            scripts.BEGUN,
            scripts.ENDED,
            "request.refused",
            "clock.correlated",
            "experience.read",
        ),
        _TOLD,
    ),
    **dict.fromkeys(
        (
            "admission",
            "admission.committed",
            "universe.bootstrapped",
            "universe.member_added",
            "universe.member_removed",
            "market.correction_made_again",
        ),
        _DATA,
    ),
    **dict.fromkeys(
        (
            "artifact.held",
            "artifact.released",
            "artifact.pinned",
            "artifact.unpinned",
            "artifact.restored",
            "artifact.verified",
            "alpha_score.registered",
            "file.kept",
            "table.made",
            "operation_file.kept",
            "operation_file.ended",
        ),
        _BODIES,
    ),
    **dict.fromkeys(
        (
            "road.approved",
            "road.wake",
            "road.checkpoint",
            "road.answer",
            "road.decided",
            "road.settled",
            "road.ended",
        ),
        _ROADS,
    ),
    **dict.fromkeys(
        (
            "registry.seeded",
            "definition.status_changed",
            "definition.renamed",
            "workspace.created",
            "workspace.opened",
            "workspace.status_changed",
            "workspace.backups_pruned",
            "setting.changed",
            "work.instructed",
            "upgrade.progress",
            "upgrade.input_facts",
            "backup.made",
            "chain.checkpointed",
            BROUGHT,
            "knowledge.revision_published",
            "knowledge.source_retired",
            "knowledge.snapshot_published",
            "data_root.restored",
        ),
        _OWN,
    ),
    **dict.fromkeys(
        (
            "book.activated",
            "book.rebalanced",
            "book.retired",
            "ledger.posted",
            "publication.released",
        ),
        _UNWRITTEN,
    ),
}
"""The kinds a backup leaves out, each with why."""
_PLACED: Final[Mapping[str, str]] = {"experience.recorded": "note_seq", "record.forgotten": "seq"}
"""The attribute by which a kind names another event's place in its log."""
_FILE_METHOD: Final = (
    f"(SELECT definition_id FROM definition_name WHERE family = 'method' AND name = '{METHOD}')"
)
_TOLD_OF_IT: Final = TOLD.format(
    file="CASE e.type WHEN 'recipe.defined' THEN json_extract(e.attrs, '$.params.file')"
    " ELSE e.subject_id END"
)
"""How many versions the maker of the file an event is about was ever said to have tried, in
whichever workspace: the mark of the file here, so a backup of one workspace says it too, as a
number beside its own event and with nothing of who else was told."""
_CHOSEN: Final = f"""
WITH tried AS (
  SELECT t.trial_id, t.selection_id, t.recipe_key FROM trial t
  JOIN selection s USING (selection_id) WHERE s.workspace_id = :workspace
), cited (id) AS (
  SELECT f.value FROM event n JOIN event_text x USING (seq), json_each(x.text, '$.lessons') l,
  json_each(l.value, '$.facts') f
  WHERE n.type = 'review.completed' AND +n.workspace_id = :workspace AND l.type = 'object'
), kept_artifact AS (
  SELECT artifact_id, type_id, selection_id, recipe_key FROM artifact
  WHERE trial_id IN (SELECT trial_id FROM tried)
  OR trial_id IS NULL AND (artifact_id IN (SELECT id FROM cited)
    OR storage = 'none' AND selection_id IN (SELECT selection_id FROM tried))
), used AS (
  SELECT selection_id, recipe_key FROM tried UNION SELECT selection_id, recipe_key
  FROM kept_artifact
), named (family, name) AS (
  SELECT 'event_type', value FROM json_each(:kinds)
  UNION SELECT 'tag', json_extract(attrs, '$.key') FROM event
  WHERE type IN ('tag.added', 'tag.removed') AND +workspace_id = :workspace
  UNION SELECT l.family, l.name FROM definition_lineage l WHERE l.definition_id IN (
    SELECT method_id FROM recipe WHERE recipe_key IN (SELECT recipe_key FROM used)
    UNION SELECT universe_id FROM selection WHERE selection_id IN (SELECT selection_id FROM used)
    UNION SELECT type_id FROM kept_artifact
    UNION SELECT metric_id FROM measure WHERE artifact_id IN {_ARTIFACTS}
    UNION SELECT p.score_metric_id FROM prediction p JOIN event r ON r.seq = p.registered_seq
    WHERE r.workspace_id = :workspace)
), defined AS (
  SELECT v.registered_seq AS seq FROM definition_version v JOIN definition_lineage l
  USING (definition_id) WHERE l.family = 'universe' AND instr(l.name, :workspace || '/filings/') = 1
  OR l.family = 'filing_price_receipt' AND instr(l.name, :workspace || '/') = 1
  OR (l.family, l.name) IN (SELECT family, name FROM named)
  AND (l.family <> 'universe' OR v.version = 1)
), starts AS (
  {STARTS.replace("?1", _FILE_METHOD)}
  UNION ALL SELECT seq, 0 FROM event
  WHERE type = 'trial' AND phase = 'started' AND +workspace_id = :workspace
), file_counts AS (
  SELECT seq, sum(sum(files)) OVER (ORDER BY seq) AS files FROM starts GROUP BY seq
)
SELECT e.*, x.text, b.body, c.event_id AS cause, (SELECT u.name FROM definition_lineage u
  WHERE e.type = 'recipe.defined' AND u.family = 'universe'
  AND u.definition_id = json_extract(e.attrs, '$.params.universe')) AS universe,
  (SELECT o.event_id FROM event o WHERE o.seq = CASE e.type
  {" ".join(f"WHEN '{k}' THEN json_extract(e.attrs, '$.{one}')" for k, one in _PLACED.items())} END
  ) AS place,
  CASE WHEN e.type = 'trial' AND e.phase = 'started' AND EXISTS (
    SELECT 1 FROM tried t JOIN recipe r USING (recipe_key)
    WHERE t.trial_id = e.subject_id AND r.method_id = {_FILE_METHOD}
  ) THEN coalesce({BACKUP_START_COUNT.format(trial="e.subject_id")},
    json_extract(e.attrs, '$.files'),
    CASE WHEN NOT EXISTS (
      SELECT 1 FROM event restored WHERE restored.type = '{BROUGHT}'
      AND e.seq BETWEEN json_extract(restored.attrs, '$.first_seq') AND restored.seq
    ) THEN (SELECT files FROM file_counts WHERE seq = e.seq) END
  ) END AS files_at_start,
  CASE WHEN e.type IN ('recipe.defined', '{TRIES_TOLD}') THEN {_TOLD_OF_IT} END AS tries_told
FROM event e LEFT JOIN event_text x USING (seq) LEFT JOIN event c ON c.seq = e.cause_seq
LEFT JOIN artifact_body b ON e.type = 'artifact.produced' AND b.artifact_id = e.subject_id
WHERE {" OR ".join(f"e.type = '{kind}' AND ({which})" for kind, which in CARRIED.items())}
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
    "place",
)
_SCHEMA: Final = pa.schema([("seq", pa.int64()), ("event", pa.string())])
"""An event a row: its place in the log it comes from, and the whole of it as one document."""
_CONTENT: Final = tuple(one for one in ENVELOPE if one not in {"seq", "cause_seq", "attrs"})
"""What an event says beside its attributes, whichever log it stands on."""


COUNTED: Final[Mapping[str, str]] = {
    "goal.set": "questions",
    goal_record.REVISED: "questions",
    "hypothesis.stated": "ideas",
    "trial.registered": "tries",
    "conclusion.drawn": "conclusions",
    "review.completed": "reviews",
    "lesson.recorded": "lessons",
    "experience.recorded": "experiences",
    "prediction.registered": "forecasts",
    "prediction.scored": "marks",
    "day.concluded": "concluded_days",
    "direction.kept": "directions",
    "person.question": "answers",
    "feedback.given": "comments",
    "decision.made": "decisions",
}
"""What a record is counted by, in the person's words, by the kind of event that makes one."""
FORWARD_DAYS: Final = "forward_days"
"""The forecasts that are a day's own book, counted apart from the rest."""


class Record(TypedDict):
    """What a backup holds of a workspace's record: the form of its rows, how many, and how many of
    each thing a person knows by name."""

    format: str
    events: int
    holds: dict[str, int]


class _Written(NamedTuple):
    """One event as this log writes it."""

    row: dict[str, Any]
    text: str | None
    body: bytes | None
    cause: str | None
    files_at_start: int | None


class Beside(NamedTuple):
    """A Task the first open of a restored workspace writes too, among the record's events."""

    task: str
    admitted_us: int
    goal: str | None
    """The goal its record says it was for."""
    write: Callable[[], None]


@contextmanager
def _log(root: Path) -> Iterator[sqlite3.Connection | None]:
    """The log of `root` as it is on the disk, the open Host's batch written out first: what is
    recorded meanwhile waits for no reader, and one statement sees one moment."""
    log = holding()
    if log is not None and resolved_path(log._root) == resolved_path(root):
        log.flush()
    if (root / "machine" / "log.sqlite").is_file():
        with read_committed_log(root) as con:
            yield con
    else:
        yield None


def read(root: Path, workspace_id: str) -> tuple[Record, list[tuple[str, pa.Table]]] | None:
    """What a backup keeps of the workspace's record on the log of `root`: the events, by the
    month each was recorded, each month in the order they were written; None where there are
    none."""
    months: dict[str, list[dict[str, Any]]] = {}
    chosen: list[dict[str, Any]] = []
    with _log(root) as con:
        if con is None:
            return None
        kinds = json.dumps(sorted(CARRIED))
        found = con.execute(_CHOSEN, {"workspace": workspace_id, "kinds": kinds})
        names = [column[0] for column in found.description]
        for values in found:
            chosen.append(dict(zip(names, values, strict=True)))
    rows = [
        {one: row[one] for one in _COLUMNS}
        | ({"files_at_start": row["files_at_start"]} if row["files_at_start"] is not None else {})
        | ({"tries_told": row["tries_told"]} if (row["tries_told"] or 1) > 1 else {})
        for row in _named(chosen)
    ]
    for row in rows:
        at = _EPOCH + timedelta(microseconds=row["recorded_us"])
        months.setdefault(f"{at:%Y-%m}", []).append(row)
    if not any(_own(row, workspace_id) for row in rows):
        return None
    record = Record(format=FORMAT, events=len(rows), holds=counted(rows))
    return record, [
        (month, pa.Table.from_pylist([_kept(row) for row in rows], schema=_SCHEMA))
        for month, rows in sorted(months.items())
    ]


def _named(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """The events without those that name another by its place where it is none of them: a place in
    one log is another event's in the next."""
    among = {row["event_id"] for row in rows}
    return [row for row in rows if row["type"] not in _PLACED or row["place"] in among]


def _kept(row: Mapping[str, Any]) -> dict[str, Any]:
    body = None if row["body"] is None else b64encode(row["body"]).decode("ascii")
    return {"seq": row["seq"], "event": canonical({**row, "body": body}).decode()}


def counted(rows: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """How many of each thing the rows hold, a thing said again counted once."""
    things: set[tuple[str, str]] = set()
    for row in rows:
        if (name := COUNTED.get(row["type"])) is None:
            continue
        attrs = json.loads(row["attrs"])
        if name == "forecasts" and attrs["target"].get("kind") == BOOK:
            name = FORWARD_DAYS
        if name == "answers" and attrs["state"] != "ANSWERED":
            continue
        by_event = row["type"] in {"conclusion.drawn", "review.completed", "lesson.recorded"}
        things.add((name, row["event_id"] if by_event else row["subject_id"] or row["event_id"]))
    return dict(sorted(Counter(name for name, _ in things).items()))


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
    for row in rows:
        if "files_at_start" in row and (
            row["type"] != "trial"
            or row["phase"] != "started"
            or type(row["files_at_start"]) is not int
            or row["files_at_start"] < 1
        ):
            raise _newer("the backup has an invalid file count for a try")
        if "tries_told" in row and (
            row["type"] not in {"recipe.defined", TRIES_TOLD}
            or type(row["tries_told"]) is not int
            or row["tries_told"] < 1
        ):
            raise _newer("the backup has an invalid count of the tries told of a file")
    return _named(rows)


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
            rows = _left(folder)
            for _ in _lacking(_Here(con, rows), rows):  # each is looked at, and nothing written
                pass


def tasks_of_tries(folder: Path) -> set[str]:
    """The Tasks that made the tries a restore left in `folder`: a try stands only beside its
    Task."""
    if not folder.is_dir():
        return set()
    made = (json.loads(one["attrs"]) for one in _left(folder) if one["type"] == "trial.registered")
    return {str(attrs["task_id"]) for attrs in made if attrs.get("task_id") is not None}


class _Here:
    """What the names and keys of another log are on this one, for the events of one backup."""

    def __init__(self, con: sqlite3.Connection, rows: Iterable[Mapping[str, Any]]) -> None:
        """Start from what this log holds of `rows` and of the events they name."""
        self.con = con
        named = {row[one] for row in rows for one in ("cause", "place")} - {None}
        self.places = _places(con, sorted(named))
        """Each named event's place in this log, and that of each written since."""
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
        if (key := _PLACED.get(row["type"])) is not None:
            # None while this log does not hold it, as before anything is written.
            attrs[key] = self.places.get(row["place"])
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
        if row["type"] == AUDIT:
            return self._received(row, attrs)
        found = self.con.execute(
            f"SELECT attrs, {', '.join(_CONTENT)} FROM event WHERE event_id = ?", (row["event_id"],)
        ).fetchone()
        if found is not None:
            said, *held = found
            other = {one for one, has in zip(_CONTENT, held, strict=True) if has != row[one]}
            if told_of_a_row(row["event_id"]):  # each data root took the row in at its own hour
                other.discard("recorded_us")
            if other or _plain(json.loads(said)) != _plain(attrs):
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

    def _received(self, row: Mapping[str, Any], attrs: Mapping[str, Any]) -> bool:
        """An audit of a company's actions is one by its receipt, whenever and on whichever data
        root it was seen: the one that stands keeps its hour and its text."""
        found = self.con.execute(
            "SELECT e.attrs, t.text FROM action_audit a JOIN event e ON e.seq = a.received_seq"
            " LEFT JOIN event_text t USING (seq) WHERE a.workspace_id = ? AND a.receipt_hash = ?",
            (row["workspace_id"], row["subject_id"]),
        ).fetchone()
        if found is None:
            return False
        if audit_says(json.loads(found[0]), found[1]) != audit_says(attrs, row["text"]):
            raise _conflict(f"{row['type']} {row['subject_id']}")
        return True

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
        # A list's name alone is what is used, and a kind is written by this product's own words.
        own = key[0] == "event_type" or ("/" not in key[1] and key[0] == "universe")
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


def _lacking(here: _Here, rows: Iterable[Mapping[str, Any]]) -> Iterator[_Written]:
    """The events this log lacks, as it writes them, each worked out once those before it stand."""
    for row in rows:
        attrs = here.attrs(row)
        if not here.stands(row, attrs):
            event = {one: row[one] for one in _CONTENT} | {"attrs": canonical(attrs).decode()}
            body = None if row["body"] is None else b64decode(row["body"], validate=True)
            yield _Written(event, row["text"], body, row["cause"], row.get("files_at_start"))


class Merged:
    """The record's events and the Tasks restored beside them, in the order they came to be: a Task
    before the first event recorded after its admission or that names it, and after its goal."""

    def __init__(self, rows: Sequence[dict[str, Any]], beside: Sequence[Beside]) -> None:
        """Start before the first of either."""
        self.rows, self.at = rows, 0
        self.tasks = {one.task: one for one in sorted(beside, key=lambda one: one.admitted_us)}
        self.set: dict[str, int] = {}
        """Where each goal is first set: a revision sets it again."""
        for k, row in enumerate(rows):
            if row["type"] in {"goal.set", goal_record.REVISED}:
                self.set.setdefault(row["subject_id"], k)

    def __iter__(self) -> Iterator[dict[str, Any]]:
        """Each event as its turn comes, the Tasks before it written."""
        while self.at < len(self.rows):
            row = self.rows[self.at]
            due = [k for k, one in self.tasks.items() if one.admitted_us < row["recorded_us"]]
            for task in (*due, *_tasks_of(row)):
                if (one := self.tasks.get(task)) is None:
                    continue
                if one.goal is not None and self.set.get(one.goal, -1) >= self.at:
                    continue  # its goal comes first
                del self.tasks[task]
                one.write()
            self.at += 1
            yield row
        for one in self.tasks.values():
            one.write()


def _tasks_of(row: Mapping[str, Any]) -> list[str]:
    named = [row["subject_id"]] if row["subject_kind"] == "task" else []
    return [one for one in (json.loads(row["attrs"]).get("task_id"), *named) if one is not None]


def admit(workspace: Path, beside: Sequence[Beside] = ()) -> int | None:
    """A Host's open: write to its log the events a restore left in the workspace's folder, and the
    Tasks it left `beside` them, all of it or none. What the log holds is left alone, so an open cut
    short is finished by the next one. Returns the events written; None where a restore left none,
    and then no Task is written either."""
    if (done := workspace / _ADMITTED).is_dir():  # an open that ended before the folder was gone
        shutil.rmtree(done)
    if not (folder := workspace / FOLDER).is_dir():
        return None
    log, rows, written = held(), _left(folder), 0
    with log.unit(durable=True) as con:
        here, first = _Here(con, rows), None
        counts: dict[str, int] = {}
        for one in _lacking(here, Merged(rows, beside)):
            row = one.row | {"cause_seq": here.places.get(one.cause)}
            place = here.places[one.row["event_id"]] = log.carry(row, one.text, one.body)
            first = first or place
            written += 1
            if one.files_at_start is not None:
                counts[row["subject_id"]] = one.files_at_start
        own = next((row["workspace_id"] for row in rows if row["workspace_id"] is not None), None)
        for row in (row for row in rows if own is not None and "tries_told" in row):
            file = row["subject_id"]
            if row["type"] != TRIES_TOLD:
                file = json.loads(row["attrs"])["params"]["file"]
            told = (own, file, row["tries_told"])
            tell_tries_in(log, con, *told, source="backup", actor=("host", "host"))
        if first is not None:
            define_in(log, con, "event_type", BROUGHT, *_BROUGHT_DEFINITION, workspace=own)
            attrs: dict[str, object] = {"first_seq": first}
            if counts:
                attrs["files_at_start"] = counts
            log.record(BROUGHT, attrs=attrs, workspace=own)
    folder.rename(done)
    shutil.rmtree(done)
    return written


def begun_elsewhere(log: HostLog, trial: str) -> bool:
    """Whether a restore brought the start of `trial` to this log. The files the log it was started
    on had tried by then are only known if the backup carried that count."""
    return bool(
        log.read(
            "SELECT 1 FROM event s JOIN event m ON m.type = ?"
            " AND s.seq BETWEEN json_extract(m.attrs, '$.first_seq') AND m.seq"
            " WHERE s.type = 'trial' AND s.subject_id = ? AND s.phase = 'started'",
            (BROUGHT, trial),
        )
    )


def _places(con: sqlite3.Connection, events: list[str]) -> dict[str | None, int]:
    """The place in this log of each event it holds."""
    asked = "SELECT event_id, seq FROM event WHERE event_id IN (SELECT value FROM json_each(?))"
    return dict(con.execute(asked, (json.dumps(events),)))
