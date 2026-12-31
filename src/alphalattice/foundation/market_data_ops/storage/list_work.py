"""How far an operation on a stock list has come, company by company, told by events of the log.

An operation takes a list's companies in for the first time, or keeps the prices of a list that
stands up to a session. It begins over one list; each of its companies is in a state of its own, and
it ends when none is left. A stop leaves it where its last event left it, and the next run goes on
from there.

What an upkeep changes in a company's prices is told before the prices are written, and that they
are written is told after. A stop between the two leaves the change told and not written: the next
run fetches the company again and joins what it finds to what was told, so nobody who builds on the
prices misses a day that moved.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from typing import Any, Final, Literal, NamedTuple

from alphalattice.foundation.data_layer.list_updates import (
    LATEST,
    Dated,
    Forms,
    tell,
    workspace_unit,
)

Kind = Literal["taking_in", "upkeep"]
_SUBJECT: Final = "list_work"
TAKEN_OVER: Final = "list_work.taken_over"
_ORDINARY: Final[dict[str, object]] = {
    "subject": _SUBJECT,
    "required": ["companies"],
    "text": "required",
}
EVENTS: Final[Forms] = {
    "list_work.begun": (
        "An operation on a stock list began; its text is the companies it works on, and the "
        "candidate list a taking in was asked for.",
        {
            "subject": _SUBJECT,
            "required": ["kind", "manifest_id", "manifest_revision", "as_of_session", "listed"],
            "text": "required",
        },
    ),
    TAKEN_OVER: (
        "An operation an earlier release worked on is taken over as it stood; its text is each of "
        "its companies.",
        {
            "subject": _SUBJECT,
            "required": [
                *("kind", "manifest_id", "manifest_revision", "as_of_session", "listed"),
                *("lifecycle", "companies", "created_us"),
            ],
            "text": "required",
        },
    ),
    "list_work.tried": (
        "An operation asks the source for companies of its list; its text names them.",
        _ORDINARY,
    ),
    "list_work.told": (
        "What an upkeep is about to change in the prices of companies; its text is each change.",
        _ORDINARY | {"durable": True},
    ),
    "list_work.written": (
        "The prices of companies stand as an upkeep told them; its text names the companies.",
        _ORDINARY,
    ),
    "list_work.moved": (
        "Companies of an operation came to another state; its text is each one's.",
        _ORDINARY,
    ),
    "list_work.carried": (
        "An operation goes on from what another one did for the same session; its text names the "
        "companies.",
        _ORDINARY | {"required": ["companies", "from"]},
    ),
    "list_work.tried_again": (
        "Companies that failed are tried once more; its text names them, with the wait that "
        "allows it.",
        _ORDINARY,
    ),
    "list_work.went": (
        "An operation on a stock list goes on, waits or is blocked.",
        {"subject": _SUBJECT, "required": ["lifecycle"]},
    ),
    "list_work.completed": (
        "An operation on a stock list has no company left to work on.",
        {"subject": _SUBJECT, "required": [], "durable": True},
    ),
    "list_work.put_off": (
        "A source asked an operation to wait before it is asked again.",
        {
            "subject": _SUBJECT,
            "required": [
                *("retry_id", "failure_code", "retry_us", "observed_workers", "next_workers"),
                *("companies_hash", "policy_hash"),
            ],
        },
    ),
    "list_work.put_off_ended": (
        "The wait a source asked for is over, and it is asked again.",
        {"subject": _SUBJECT, "required": ["retry_id"]},
    ),
}
"""Each event of an operation on a list: what it says, and its form."""


class Work(NamedTuple):
    """One operation as its events left it."""

    work_id: str
    kind: Kind
    candidate_hash: str | None
    manifest_id: str
    manifest_revision: str
    history_start: str | None
    as_of_session: str
    listed: int
    """The companies of the whole list, of which the operation may work on a few."""
    lifecycle: str
    quality_hash: str | None
    taken_manifest_id: str | None
    taken_manifest_revision: str | None
    created_us: int
    updated_us: int


class Company(NamedTuple):
    """One company of an operation as its events left it."""

    listing_id: str
    symbol: str
    calendar_id: str | None
    state: str
    failure_code: str | None
    through: str | None
    attempts: int
    grant_receipt_hash: str | None
    grant_wait_us: int | None
    grant_used_us: int | None
    updated_us: int
    change: dict[str, Any] | None
    """What the operation changed in its prices, or why it failed."""
    told: dict[str, Any] | None
    """A change that was told and never said to be written."""


class PutOff(NamedTuple):
    """A wait a source asked an operation for."""

    retry_id: str
    failure_code: str
    retry_us: int
    observed_workers: int
    next_workers: int
    companies_hash: str
    policy_hash: str
    created_us: int
    ended_us: int | None


class Moved(NamedTuple):
    """A company's next state; no `through` or `change` leaves the one that stands."""

    listing_id: str
    state: str
    failure_code: str | None = None
    through: str | None = None
    change: Mapping[str, Any] | None = None


_STOOD: Final = """WITH said AS (
  SELECT subject_id AS work_id, seq, occurred_us,
    coalesce(json_extract(attrs, '$.lifecycle'), 'COMPLETED') AS lifecycle,
    json_extract(attrs, '$.quality_hash') AS quality,
    json_extract(attrs, CASE type WHEN 'list_work.taken_over' THEN '$.taken_manifest_id'
      ELSE '$.manifest_id' END) AS list,
    json_extract(attrs, CASE type WHEN 'list_work.taken_over' THEN '$.taken_manifest_revision'
      ELSE '$.manifest_revision' END) AS revision
  FROM event WHERE type IN ('list_work.taken_over', 'list_work.went', 'list_work.completed')
    AND +workspace_id = ?1 AND occurred_us <= ?4
), stood AS (
  SELECT w.workspace_id, w.work_id, w.kind, w.candidate_hash, w.manifest_id, w.manifest_revision,
    w.history_start, w.as_of_session, w.listed, coalesce(s.lifecycle, 'RUNNING') AS lifecycle,
    (SELECT quality FROM said WHERE said.work_id = w.work_id AND quality IS NOT NULL
      ORDER BY seq DESC LIMIT 1) AS quality_hash,
    (SELECT list FROM said WHERE said.work_id = w.work_id AND list IS NOT NULL
      ORDER BY seq DESC LIMIT 1) AS taken_manifest_id,
    (SELECT revision FROM said WHERE said.work_id = w.work_id AND revision IS NOT NULL
      ORDER BY seq DESC LIMIT 1) AS taken_manifest_revision,
    w.created_us, coalesce(s.occurred_us, w.created_us) AS updated_us
  FROM list_work w LEFT JOIN said s
    ON s.seq = (SELECT max(seq) FROM said WHERE said.work_id = w.work_id)
  WHERE w.workspace_id = ?1 AND w.created_us <= ?4
) """
"""The operations as they stood at a moment, `?4`, by the events told of them by then."""
_WORK: Final = f"SELECT {', '.join(Work._fields)} FROM list_work WHERE workspace_id = ?1"
_STATES: Final = tuple(name for name in Company._fields if name not in {"change", "told"})


def _text(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def tried_again(
    companies: Iterable[Company],
    *,
    maximum_attempts: int,
    never: Collection[str],
    grants: Mapping[str, tuple[str, int]],
    at_us: int,
) -> list[tuple[str, str | None, int | None]]:
    """The companies that failed and may be tried once more, each with the wait that grants it the
    attempt, or None when a later observation uses its remaining ordinary attempt. A wait grants
    once. A failure of `never`, or one of no name beside them, is not tried again."""
    again: list[tuple[str, str | None, int | None]] = []
    for one in companies:
        if one.state != "FAILED" or (
            never and (one.failure_code is None or one.failure_code in never)
        ):
            continue
        if one.attempts < maximum_attempts:
            if one.updated_us < at_us:
                again.append((one.listing_id, None, None))
        elif (grant := grants.get(one.listing_id)) not in {
            None,
            (one.grant_receipt_hash, one.grant_wait_us),
        }:
            again.append((one.listing_id, *grant))
    return again


@dataclass(frozen=True, slots=True)
class ListWork(Dated):
    """The operations on one workspace's stock lists."""

    @contextmanager
    def _telling(self, work_id: str, at_us: int) -> Iterator[Callable[..., None]]:
        """What is read and what it decides, as one unit: `say(type, attrs, text)`."""
        with workspace_unit(self.workspace_id) as (log, connection, workspace):
            say = partial(tell, log, connection, EVENTS, workspace)

            def told(type_: str, attrs: Mapping[str, object], text: object = None) -> None:
                body = None if text is None else _text(text)
                say(type_, work_id, attrs, occurred_us=at_us, text=body)

            yield told

    def one(self, work_id: str) -> Work | None:
        """The operation of this name; None where none ever began."""
        rows = self._read(f"{_WORK} AND work_id = ?2", work_id)
        return Work(*rows[0]) if rows else None

    def newest(
        self,
        market_profile: str,
        lifecycles: Collection[str],
        *,
        whole: bool = False,
        left_a_list: bool = False,
    ) -> Work | None:
        """The taking in of a market that last came to one of these lifecycles: a `whole` one works
        on every company of its list, and one that `left_a_list` had companies to take in.
        How one stood at a frozen copy's moment is what its last event by then said."""
        then, stood = ("", "list_work") if self.cutoff_us == LATEST else (_STOOD, "stood")
        rows = self._read(
            f"{then}SELECT {', '.join(Work._fields)} FROM {stood} WHERE workspace_id = ?1"
            " AND kind = 'taking_in' AND lifecycle IN (SELECT value FROM json_each(?2))"
            " AND substr(manifest_id, 1, length(?3)) = ?3 AND updated_us <= ?4"
            " AND (?5 = 0 OR listed = (SELECT count(*) FROM list_work_company c"
            f" WHERE c.workspace_id = {stood}.workspace_id AND c.work_id = {stood}.work_id))"
            " AND (?6 = 0 OR taken_manifest_id IS NOT NULL)"
            " ORDER BY updated_us DESC, work_id DESC LIMIT 1",
            *(_text(sorted(lifecycles)), f"{market_profile}:acquisition:", self.cutoff_us),
            *(int(whole), int(left_a_list)),
        )
        return Work(*rows[0]) if rows else None

    def candidate(self, work_id: str) -> dict[str, Any]:
        """The candidate list a taking in was asked for."""
        [(text,)] = self._read(
            "SELECT text FROM list_work JOIN event_text ON seq = begun_seq"
            " WHERE workspace_id = ?1 AND work_id = ?2",
            work_id,
        )
        document: dict[str, Any] = json.loads(text)["candidate"]
        return document

    def sessions(self) -> dict[str, str]:
        """The session each operation works up to."""
        rows = self._read("SELECT work_id, as_of_session FROM list_work WHERE workspace_id = ?1")
        return {str(work): str(session) for work, session in rows}

    def companies(self, work_id: str) -> list[Company]:
        """The companies of an operation by symbol, each as its last event left it."""
        rows = self._read(
            f"SELECT {', '.join(_STATES)}, change_seq, told_seq FROM list_work_company"
            " WHERE workspace_id = ?1 AND work_id = ?2 ORDER BY symbol, listing_id",
            work_id,
        )
        said = sorted({seq for *_, changed, told in rows for seq in (changed, told) if seq})
        texts = self._read(
            "SELECT seq, text FROM event_text WHERE ?1 IS NOT NULL"
            " AND seq IN (SELECT value FROM json_each(?2))",
            _text(said),
        )
        changes = {seq: json.loads(text)["changes"] for seq, text in texts}
        return [
            Company(
                *stands,
                *(None if seq is None else changes[seq][stands[0]] for seq in (changed, told)),
            )
            for *stands, changed, told in rows
        ]

    def counts(self, work_id: str) -> dict[str, int]:
        """How many companies of an operation are in each state."""
        rows = self._read(
            "SELECT state, count(*) FROM list_work_company"
            " WHERE workspace_id = ?1 AND work_id = ?2 GROUP BY state ORDER BY state",
            work_id,
        )
        return {str(state): int(count) for state, count in rows}

    def begin(
        self,
        work_id: str,
        kind: Kind,
        *,
        manifest_id: str,
        manifest_revision: str,
        as_of_session: str,
        listed: int,
        companies: Sequence[tuple[str, str, str | None]],
        at_us: int,
        history_start: str | None = None,
        candidate: tuple[str, Mapping[str, Any]] | None = None,
    ) -> None:
        """Begin an operation over a list, or find the one of this name that began over the same.

        Args:
            companies: Each company's id, symbol and calendar, in the list's order.
            candidate: The hash and the document of the candidate list a taking in was asked for.

        Raises:
            ValueError: One of this name began over another list, session or companies.
        """
        candidate_hash, document = candidate or (None, None)
        given = (kind, candidate_hash, manifest_id, manifest_revision, history_start, as_of_session)
        with self._telling(work_id, at_us) as say:
            if (stands := self.one(work_id)) is not None:
                if stands[1:7] != given:
                    raise ValueError(f"{work_id} is already bound to different immutable input")
                known = self._read(
                    "SELECT listing_id FROM list_work_company"
                    " WHERE workspace_id = ?1 AND work_id = ?2",
                    work_id,
                )
                if {row[0] for row in known} != {row[0] for row in companies}:
                    raise ValueError(f"{work_id} is already bound to a different work scope")
                return
            attrs = {
                "kind": kind,
                "candidate_hash": candidate_hash,
                "manifest_id": manifest_id,
                "manifest_revision": manifest_revision,
                "history_start": history_start,
                "as_of_session": as_of_session,
                "listed": listed,
            }
            once = {row[0]: row for row in reversed(companies)}
            say(
                "list_work.begun",
                {name: value for name, value in attrs.items() if value is not None},
                {"companies": list(reversed(once.values())), "candidate": document},
            )

    def move(self, work_id: str, companies: Sequence[Moved], *, at_us: int) -> None:
        """Bring companies to their next states, all of them or none.

        Raises:
            ValueError: One is named twice, or the operation has it not.
        """
        if not companies:
            return
        self._known(work_id, [one.listing_id for one in companies])
        changes = {one.listing_id: one.change for one in companies if one.change is not None}
        with self._telling(work_id, at_us) as say:
            say(
                "list_work.moved",
                {"companies": len(companies)},
                {"companies": [one[:4] for one in companies], "changes": changes},
            )

    def _known(self, work_id: str, companies: Sequence[str], state: str | None = None) -> None:
        """Refuse companies named twice, or that the operation has not, or not in this state."""
        [(known,)] = self._read(
            "SELECT count(*) FROM list_work_company WHERE workspace_id = ?1 AND work_id = ?2"
            " AND listing_id IN (SELECT value FROM json_each(?3)) AND (?4 IS NULL OR state = ?4)",
            *(work_id, _text(list(companies)), state),
        ) or [(0,)]
        if len(set(companies)) != len(companies):
            raise ValueError("an operation's companies are named once each")
        if known != len(companies):
            raise ValueError(
                f"{work_id}: listing "
                + ("does not exist" if state is None else f"is not {state.lower()}")
            )

    def attempt(self, work_id: str, companies: Sequence[str], *, at_us: int) -> None:
        """Count one attempt of each company before its source is asked; it spends a grant that was
        held for it.

        Raises:
            ValueError: One of them is not pending; none is counted.
        """
        with self._telling(work_id, at_us) as say:
            self._known(work_id, companies, "PENDING")
            say("list_work.tried", {"companies": len(companies)}, {"companies": list(companies)})

    def tell_changes(
        self, work_id: str, changes: Mapping[str, tuple[str, Mapping[str, Any]]], *, at_us: int
    ) -> None:
        """Say what is about to change in companies' prices, by company: the session they reach and
        the change. It is on the disk when this returns, so the prices may be written."""
        if not changes:
            return
        with self._telling(work_id, at_us) as say:
            self._known(work_id, list(changes))
            say(
                "list_work.told",
                {"companies": len(changes)},
                {
                    "companies": [[one, through] for one, (through, _) in changes.items()],
                    "changes": {one: change for one, (_, change) in changes.items()},
                },
            )

    def written(self, work_id: str, companies: Sequence[str], *, at_us: int) -> None:
        """Say that companies' prices stand as they were told."""
        if not companies:
            return
        with self._telling(work_id, at_us) as say:
            say("list_work.written", {"companies": len(companies)}, {"companies": list(companies)})

    def carry(
        self, source: str, target: str, *, excluded: Collection[str], at_us: int
    ) -> tuple[str, ...]:
        """Go on from what another operation brought up to the same session: each company it
        updated, that this one has yet to, stands updated here by the same change, and a change it
        told and never said to be written is told here too, of the `excluded` as well.

        Returns:
            The companies that stand updated.

        Raises:
            ValueError: This operation never began, or works up to another session.
        """
        with self._telling(target, at_us) as say:
            if source == target or (first := self.one(source)) is None:
                return ()
            if (going := self.one(target)) is None:
                raise ValueError(f"{target} does not exist")
            if first.as_of_session != going.as_of_session:
                raise ValueError("verified maintenance prefix has different immutable inputs")
            rows = self._read(
                "SELECT t.listing_id, s.told_seq IS NOT NULL FROM list_work_company t"
                " JOIN list_work_company s USING (workspace_id, listing_id, symbol)"
                " WHERE t.workspace_id = ?1 AND t.work_id = ?2 AND s.work_id = ?3"
                " AND t.state = 'PENDING' AND t.told_seq IS NULL AND (s.told_seq IS NOT NULL"
                " OR s.state = 'UPDATED' AND s.change_seq IS NOT NULL"
                " AND t.listing_id NOT IN (SELECT value FROM json_each(?4)))"
                " ORDER BY t.listing_id",
                *(target, source, _text(sorted(excluded))),
            )
            carried = tuple(one for one, told in rows if not told)
            if rows:
                say(
                    "list_work.carried",
                    {"companies": len(rows), "from": source},
                    {"companies": [one for one, _ in rows]},
                )
        return carried

    def try_again(
        self,
        work_id: str,
        *,
        maximum_attempts: int,
        never: Collection[str],
        grants: Mapping[str, tuple[str, int]],
        at_us: int,
    ) -> tuple[str, ...]:
        """Reopen the companies that failed and may be tried once more: those with an attempt left,
        and those a wait that has passed grants one. The same wait grants once.

        Args:
            never: The failures that are never tried again.
            grants: By company, the receipt and the hour of the wait that grants an attempt.
        """
        with self._telling(work_id, at_us) as say:
            again = tried_again(
                self.companies(work_id),
                maximum_attempts=maximum_attempts,
                never=never,
                grants=grants,
                at_us=at_us,
            )
            if again:
                say("list_work.tried_again", {"companies": len(again)}, {"companies": again})
                say("list_work.went", {"lifecycle": "RUNNING"})
        return tuple(sorted(one[0] for one in again))

    def go(self, work_id: str, lifecycle: str, *, at_us: int) -> None:
        """Say that an operation goes on, waits, is blocked, or has no company left.

        Raises:
            ValueError: It never began.
        """
        with self._telling(work_id, at_us) as say:
            if self.one(work_id) is None:
                raise ValueError(f"{work_id} does not exist")
            if lifecycle == "COMPLETED":
                say("list_work.completed", {})
            else:
                say("list_work.went", {"lifecycle": lifecycle})

    def take_in(
        self,
        work_id: str,
        *,
        quality_hash: str,
        manifest_id: str,
        manifest_revision: str,
        at_us: int,
    ) -> None:
        """Say that a list was taken in, and which list its companies left.

        Raises:
            ValueError: The operation never began.
        """
        with self._telling(work_id, at_us) as say:
            if self.one(work_id) is None:
                raise ValueError(f"{work_id} does not exist")
            attrs = {
                "quality_hash": quality_hash,
                "manifest_id": manifest_id,
                "manifest_revision": manifest_revision,
            }
            say("list_work.completed", attrs)

    def waits(self, work_id: str) -> list[PutOff]:
        """The waits a source asked an operation for, the newest first."""
        rows = self._read(
            f"SELECT {', '.join(PutOff._fields)} FROM list_work_put_off"
            " WHERE workspace_id = ?1 AND work_id = ?2 ORDER BY created_us DESC, retry_id DESC",
            work_id,
        )
        return [PutOff(*row) for row in rows]

    def put_off(self, work_id: str, wait: PutOff) -> None:
        """Say that a source asked for a wait, and that the operation waits.

        Raises:
            ValueError: A wait of this name was asked for otherwise.
        """
        with self._telling(work_id, wait.created_us) as say:
            stands = [one for one in self.waits(work_id) if one.retry_id == wait.retry_id]
            if stands and stands[0][:7] != wait[:7]:
                raise ValueError("hydration deferred identity was reused with different content")
            if not stands:
                said = wait._asdict()
                del said["created_us"], said["ended_us"]
                say("list_work.put_off", said)
            say("list_work.went", {"lifecycle": "DEFERRED"})

    def end_wait(self, work_id: str, retry_id: str, *, at_us: int) -> PutOff:
        """Say that a wait is over and the operation goes on.

        Raises:
            KeyError: No such wait was asked for.
            ValueError: It is over already, or its hour has not come.
        """
        with self._telling(work_id, at_us) as say:
            found = [one for one in self.waits(work_id) if one.retry_id == retry_id]
            if not found:
                raise KeyError(f"unknown hydration deferred: {retry_id}")
            if found[0].ended_us is not None:
                raise ValueError("hydration deferred is already resolved")
            if at_us < found[0].retry_us:
                raise ValueError("hydration deferred retry is not due")
            say("list_work.put_off_ended", {"retry_id": retry_id})
            say("list_work.went", {"lifecycle": "RUNNING"})
        return found[0]


__all__ = ["EVENTS", "TAKEN_OVER", "Company", "ListWork", "Moved", "PutOff", "Work", "tried_again"]
