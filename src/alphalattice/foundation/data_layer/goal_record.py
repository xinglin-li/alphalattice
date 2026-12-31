"""A goal, and all that was asked, done and said under it, as events of the machine's log.

`goal.revised` is the one write of a revision: its text is the revision's own bytes. What a goal is
now, the list of them and what an earlier release told by `goal.set` are read from it. An entry of
who did what has its place in the record it stands in, a goal's or, where no goal owns the work,
the Task's; both are given in the unit that writes it. An outside receipt is found by its key, and
the first answer to it stands. A committee or a review's thread names its goal here, and its seed
stands in the private store alone.

Only the Host writes. Any other process reads what is committed.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, NamedTuple

from alphalattice.foundation.data_layer import private_store
from alphalattice.foundation.data_layer.history_runtime import _array_reader, held, opened_log
from alphalattice.foundation.data_layer.list_updates import Forms
from alphalattice.foundation.data_layer.log import HostLog, define_in

REVISED: Final = "goal.revised"
BOUND: Final = "goal.session_bound"
FILED: Final = "goal.receipt_filed"
ENTERED: Final = "goal.entry_recorded"
UPDATE_ENTERED: Final = "update.entry_recorded"
PLACED: Final = "committee.placed"
_DURABLE: Final = {"durable": True}
EVENTS: Final[Forms] = {
    REVISED: (
        "A goal was opened, revised or ended; its text is the whole revision, as it was sealed.",
        {
            "subject": "goal",
            "required": ["goal_hash", "revision", "state", "kind", "title"],
            "text": "optional",
        }
        | _DURABLE,
    ),
    BOUND: (
        "An agent's session took a goal: its work counts toward it from then on.",
        {"subject": "agent_session", "required": ["goal"], "text": "none"} | _DURABLE,
    ),
    FILED: (
        "Something said from outside was filed under the goal its session held, or under none.",
        {"subject": "goal_receipt", "required": ["goal_id"], "text": "none"} | _DURABLE,
    ),
    ENTERED: (
        "Something was asked, done or said under a goal; its text is the entry.",
        {"subject": "goal", "required": ["place"], "text": "optional", "durable": False},
    ),
    UPDATE_ENTERED: (
        "An update no goal owns was run or decided by the person's own rule; its text says how.",
        {"subject": "task", "required": ["place"], "text": "optional", "durable": False},
    ),
    PLACED: (
        "An update's committee, or a review's thread, stands under a goal.",
        {"subject": "committee", "required": ["goal_id"], "text": "none"} | _DURABLE,
    ),
}
"""Each event of a goal's record: what it says, and its form."""
NOT_RESTORED: Final = "goal.private_text_absent"
UNSAID: Final = '{"withheld": true}'
"""An entry whose text was not restored: it keeps its place, and says nothing more."""

_ROW: Final = "e.subject_id, e.event_id, e.attrs, t.text"
_REVISIONS: Final = (
    f"SELECT {_ROW}, e.workspace_id FROM event e LEFT JOIN event_text t USING (seq)"
    f" WHERE e.type = '{REVISED}'"
)
_HEAD: Final = (
    f"{_REVISIONS} AND e.workspace_id = ? AND e.subject_id = ? ORDER BY e.seq DESC LIMIT 1"
)
_BY_HASH: Final = f"{_REVISIONS} AND json_extract(e.attrs, '$.goal_hash') = ?"
_GOALS: Final = (
    f"SELECT DISTINCT subject_id FROM event WHERE type = '{REVISED}' AND workspace_id = ?"
    " ORDER BY subject_id"
)
_DECLARED: Final = (
    f"SELECT subject_id FROM event WHERE type = '{REVISED}' AND workspace_id = ?"
    " AND json_extract(attrs, '$.declared') = ? ORDER BY seq LIMIT 1"
)
_LAST: Final = (
    "SELECT attrs FROM event WHERE type = ? AND subject_id = ? AND +workspace_id = ?"
    " ORDER BY seq DESC LIMIT 1"
)
_FIRST: Final = _LAST.replace("DESC ", "")
_ENTRIES: Final = (
    "SELECT ifnull(json_extract(e.attrs, '$.withheld'), 0), e.event_id, t.text"
    " FROM event e LEFT JOIN event_text t USING (seq)"
    f" WHERE e.type IN ('{ENTERED}', '{UPDATE_ENTERED}') AND e.subject_id = ?"
    " AND +e.workspace_id = ? ORDER BY e.seq"
)
_OF_A_TYPE: Final = (
    "SELECT DISTINCT subject_id FROM event WHERE type = ? AND +workspace_id = ? ORDER BY subject_id"
)


class Revision(NamedTuple):
    """One revision as its event holds it."""

    goal_id: str
    goal_hash: str
    workspace_id: str
    text: str
    """The revision's own bytes, as text."""


class Entry(NamedTuple):
    """Something recorded under a goal, or under a Task where no goal owns it."""

    text: str
    """The entry, one JSON object."""
    attrs: Mapping[str, object] = {}
    """What it is found by beside its place."""


def session_key(vendor: str, session: str) -> str:
    """What an agent's session is named by: its vendor and its own id."""
    return f"{vendor}/{session}"


@dataclass(frozen=True, slots=True)
class Writing:
    """The Host's log in one open unit, for one workspace's goals."""

    log: HostLog
    connection: sqlite3.Connection
    workspace_id: str

    def tell(
        self,
        type_: str,
        subject: str,
        attrs: Mapping[str, object],
        *,
        text: str | None = None,
        durable: bool = False,
        **more: Any,
    ) -> None:
        """Append one event of the record, its type registered by the first one."""
        words, form = EVENTS[type_]
        define_in(
            *(self.log, self.connection, "event_type", type_, words),
            {"work": False} | form,
            workspace=self.workspace_id,
        )
        self.log.record(
            type_,
            (str(form["subject"]), subject),
            attrs,
            text=text,
            workspace=self.workspace_id,
            node="goals",
            durable=durable,
            **more,
        )

    def revise(
        self, goal_id: str, body: str, attrs: Mapping[str, object], actor: tuple[str, str]
    ) -> None:
        """The next revision of a goal, by its own bytes; the log refuses one that does not follow
        the last (`project`)."""
        self.tell(REVISED, goal_id, attrs, text=body, actor=actor)

    def enter(self, ledger: str, entry: Entry, *, durable: bool) -> int:
        """Record one entry under a goal, or under the Task of this id; its place there."""
        goal = "SELECT 1 FROM event WHERE type = ? AND workspace_id = ? AND subject_id = ? LIMIT 1"
        known = self.connection.execute(goal, (REVISED, self.workspace_id, ledger)).fetchone()
        type_ = UPDATE_ENTERED if known is None else ENTERED
        last = self.connection.execute(_LAST, (type_, ledger, self.workspace_id)).fetchone()
        place = 0 if last is None else int(json.loads(last[0])["place"]) + 1
        self.tell(type_, ledger, {"place": place, **entry.attrs}, text=entry.text, durable=durable)
        return place


@dataclass(frozen=True, slots=True)
class GoalRecord:
    """The goals of one workspace on the log."""

    workspace_id: str
    root: Path | None = None
    """The data root to read, where it may be another than this process's own."""

    @contextmanager
    def writing(self) -> Iterator[Writing]:
        """One unit of the log: what it reads and all it writes, whole or not at all."""
        opened = opened_log()
        log = opened[0] if opened is not None else held()  # the one `_read` reads
        with log.unit() as connection:
            yield Writing(log, connection, self.workspace_id)

    def _read(self, sql: str, *given: object) -> tuple[Path, Sequence[Sequence[Any]]]:
        with _array_reader(self.root) as (root, read):
            rows: Sequence[Sequence[Any]] = read(sql, given)
        return root, rows

    def _private(self, root: Path, event_id: str) -> str | None:
        """A text that held a key: it stands in the private store of the computer it was written
        on, and no backup carries it."""
        return private_store.kept(root, self.workspace_id, private_store.WITHHELD, event_id)

    def _revisions(self, sql: str, *given: object) -> list[Revision]:
        root, rows = self._read(sql, *given)
        found = []
        for goal, event_id, attrs, text, workspace in rows:
            said = json.loads(attrs)
            body = self._private(root, event_id) if said.get("withheld") else text
            if body is None:
                raise ValueError(NOT_RESTORED)
            found.append(Revision(goal, said["goal_hash"], workspace, body))
        return found

    def goals(self) -> tuple[str, ...]:
        """Every goal of the workspace, by its id."""
        return tuple(str(row[0]) for row in self._read(_GOALS, self.workspace_id)[1])

    def head(self, goal_id: str) -> Revision | None:
        """A goal's last revision."""
        return next(iter(self._revisions(_HEAD, self.workspace_id, goal_id)), None)

    def revision(self, goal_hash: str) -> Revision | None:
        """The revision of this hash, whichever workspace it is of."""
        return next(iter(self._revisions(_BY_HASH, goal_hash)), None)

    def declared(self, key: str) -> str | None:
        """The goal opened under this declaration and opener."""
        rows = self._read(_DECLARED, self.workspace_id, key)[1]
        return str(rows[0][0]) if rows else None

    def _of(self, sql: str, type_: str, subject: str) -> dict[str, Any] | None:
        rows = self._read(sql, type_, subject, self.workspace_id)[1]
        return json.loads(rows[0][0]) if rows else None

    def bound(self, vendor: str, session: str) -> str | None:
        """The goal an agent's session last took."""
        said = self._of(_LAST, BOUND, session_key(vendor, session))
        return None if said is None else str(said["goal"])

    def receipt(self, key: str) -> dict[str, Any] | None:
        """What was answered to the first receipt of this key."""
        return self._of(_FIRST, FILED, key)

    def committee(self, task: str) -> dict[str, Any] | None:
        """The goal an update's committee, or a review's thread, stands under."""
        return self._of(_FIRST, PLACED, task)

    def committees(self) -> tuple[str, ...]:
        """The updates and threads that have one, by id."""
        return self._subjects(PLACED)

    def updates(self) -> tuple[str, ...]:
        """The Tasks no goal owns that something is recorded under, by id."""
        return self._subjects(UPDATE_ENTERED)

    def _subjects(self, type_: str) -> tuple[str, ...]:
        return tuple(str(row[0]) for row in self._read(_OF_A_TYPE, type_, self.workspace_id)[1])

    def entries(self, ledger: str) -> list[Any]:
        """What was recorded under a goal or a Task, oldest first, the caller's own to change."""
        root, rows = self._read(_ENTRIES, ledger, self.workspace_id)
        said = [
            (self._private(root, event) or UNSAID) if apart else text for apart, event, text in rows
        ]
        entries: list[Any] = json.loads(f"[{','.join(said)}]")
        return entries

    def seed(self, task: str) -> str | None:
        """The seed the keys of a committee's members come from; None where it was restored
        without."""
        with _array_reader(self.root) as (root, _read):
            return private_store.kept(root, self.workspace_id, private_store.SEED, task)

    def keep_seed(self, task: str, seed: str) -> None:
        """Keep a seed before the committee is placed; one kept already stands."""
        with _array_reader(self.root) as (root, _read):
            private_store.keep(root, self.workspace_id, private_store.SEED, {task: seed})


__all__ = [
    "BOUND",
    "ENTERED",
    "EVENTS",
    "FILED",
    "NOT_RESTORED",
    "PLACED",
    "REVISED",
    "UNSAID",
    "UPDATE_ENTERED",
    "Entry",
    "GoalRecord",
    "Revision",
    "Writing",
    "session_key",
]
