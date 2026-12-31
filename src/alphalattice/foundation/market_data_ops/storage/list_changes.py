"""What a workspace's stock list is about to become, told by events of the log.

The list's source is read day by day. A list that differs from the approved one waits until it is
settled, is proposed, is approved by a person or by the rule they said yes to, and comes into force
once its companies are taken in.

The workspace's own record of its list stands in another store. So a change is told as going into
force first, with the hour that record is to bear, and as in force after the record has moved. After
a stop between the two the record's hour says which it was, since nothing else moves it.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import Any, Final, NamedTuple

from alphalattice.foundation.data_layer.input_decisions import LATEST
from alphalattice.foundation.data_layer.list_updates import Forms, log_rows, tell, workspace_unit

_CHANGE: Final = "list_change"
_IN_FORCE: Final[dict[str, object]] = {
    "subject": _CHANGE,
    "required": ["lifecycle", "manifest_revision"],
    "durable": True,
}
EVENTS: Final[Forms] = {
    "list_source.read": (
        "The source of a stock list was read, and gave the list named here by its hash.",
        {
            "subject": "list_source",
            "required": [
                *("observation_hash", "membership_hash", "source_hash"),
                "first_eligible_session",
            ],
        },
    ),
    "list_waiting.kept": (
        "A list that differs from the approved one waits until it is settled; its text is the "
        "list, where it is another than the one that waited before.",
        {"subject": "list_waiting", "required": ["read_on", "settled"], "text": "optional"},
    ),
    "list_waiting.ended": (
        "No list waits any more: it was taken, asked about, or the source gave the approved one.",
        {"subject": "list_waiting", "required": []},
    ),
    "list_change.proposed": (
        "A change of a stock list is proposed; its text is who joins, who leaves and who is only "
        "renamed.",
        {
            "subject": _CHANGE,
            "required": ["market_profile", "membership_fingerprint"],
            "text": "required",
        },
    ),
    "list_change.approved": (
        "A change of a stock list is approved; its text is who approved it.",
        {"subject": _CHANGE, "required": [], "text": "optional", "durable": True},
    ),
    "list_change.going": (
        "A change of a stock list goes into force: the workspace's own record of its list moves "
        "next, and bears this hour.",
        _IN_FORCE,
    ),
    "list_change.in_force": (
        "A change of a stock list is in force: the workspace's own record of its list has moved.",
        _IN_FORCE,
    ),
}
"""Each event of a list's change and of its source: what it says, and its form."""


class Change(NamedTuple):
    """One change of a list as its events left it."""

    change_id: str
    market_profile: str
    prior_revision: str | None
    next_revision: str | None
    fingerprint: str
    joins: int
    leaves: int
    lifecycle: str
    created_us: int
    approved_us: int | None
    activated_us: int | None
    going_us: int | None
    """The hour the workspace's record is to bear, until the change is said to be in force."""
    going_lifecycle: str | None
    going_revision: str | None


class Said(NamedTuple):
    """The words of a change: its companies by ticker, and who approved it."""

    additions: tuple[str, ...]
    removals: tuple[str, ...]
    renamed: tuple[tuple[str, str], ...]
    approved_by: dict[str, Any] | None


class Reading(NamedTuple):
    """What the source of a list gave at one reading."""

    observation_hash: str
    observed_us: int
    previous_us: int | None
    membership_hash: str
    source_hash: str
    first_eligible_session: str


class Waiting(NamedTuple):
    """A list that waits, the days that read it in turn, and whether it is settled."""

    document: dict[str, Any]
    read_on: tuple[str, ...]
    settled: bool


_CHANGES: Final = f"SELECT {', '.join(Change._fields)} FROM list_change WHERE workspace_id = ?1"


def _text(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def as_it_stands(change: Change, changed: Mapping[str, int]) -> Change:
    """A change that was told as going into force and never as in force, as it is: in force where
    the workspace's record of the list bears its very hour, and else not yet.

    Args:
        changed: The hour each market's list last changed at, by the workspace's own record.
    """
    if change.going_us is None or changed.get(change.market_profile) != change.going_us:
        return change
    assert change.going_lifecycle is not None
    return change._replace(
        lifecycle=change.going_lifecycle,
        next_revision=change.going_revision,
        activated_us=change.going_us,
    )


@dataclass(frozen=True, slots=True)
class ListChanges:
    """The changes of one workspace's stock lists."""

    workspace_id: str | None
    """None for a folder the log knows no workspace by: nothing was ever told of its lists."""
    cutoff_us: int = LATEST
    """The last moment a frozen copy knows of."""
    changed: Callable[[], Mapping[str, int]] = dict
    """The hour each market's list last changed at, by the workspace's own record."""

    @contextmanager
    def _telling(self) -> Iterator[Callable[..., None]]:
        """One unit of what is read and what it decides: `say(type, subject, hour, attrs, text)`."""
        with workspace_unit(self.workspace_id) as (log, connection, workspace):

            def say(
                type_: str,
                subject: str,
                at_us: int,
                attrs: Mapping[str, object],
                text: object = None,
            ) -> None:
                stated = {name: value for name, value in attrs.items() if value is not None}
                body = None if text is None else _text(text)
                about = (log, connection, EVENTS, workspace, type_, subject, stated)
                tell(*about, occurred_us=at_us, text=body)

            yield say

    def _read(self, sql: str, *given: object) -> Sequence[Sequence[Any]]:
        rows: Sequence[Sequence[Any]] = log_rows(sql, (self.workspace_id, *given))
        return rows

    def _settled(self) -> ListChanges:
        """The same with the workspace's hours read now: no store is asked while the log is held."""
        hours = self.changed()
        return replace(self, changed=lambda: hours)

    def _stands(self, change: Change) -> Change:
        return change if change.going_us is None else as_it_stands(change, self.changed())

    def one(self, change_id: str) -> Change | None:
        """The change of this name as it stands; None where none was proposed."""
        rows = self._read(f"{_CHANGES} AND change_id = ?2", change_id)
        return self._stands(Change(*rows[0])) if rows else None

    def said(self, change_id: str) -> Said:
        """The companies of a change, and who approved it."""
        [(proposed, approved)] = self._read(
            "SELECT p.text, a.text FROM list_change JOIN event_text p ON p.seq = proposed_seq"
            " LEFT JOIN event_text a ON a.seq = approved_seq"
            " WHERE workspace_id = ?1 AND change_id = ?2",
            change_id,
        )
        words = json.loads(proposed)
        return Said(
            tuple(words["additions"]),
            tuple(words["removals"]),
            tuple((old, new) for old, new in words["renamed"]),
            None if approved is None else json.loads(approved),
        )

    def in_force(self, market_profile: str) -> list[Change]:
        """The changes of a market's list that came into force, the last one first."""
        rows = self._read(
            f"{_CHANGES} AND market_profile = ?2"
            " AND (activated_us IS NOT NULL OR going_us IS NOT NULL)",
            market_profile,
        )
        stand = [self._stands(Change(*row)) for row in rows]
        known = [
            one
            for one in stand
            if one.activated_us is not None and one.activated_us <= self.cutoff_us
        ]
        return sorted(
            known, key=lambda one: (one.activated_us, one.created_us, one.change_id), reverse=True
        )

    def propose(
        self,
        change_id: str,
        *,
        market_profile: str,
        prior_revision: str | None,
        fingerprint: str,
        additions: Sequence[str],
        removals: Sequence[str],
        renamed: Sequence[tuple[str, str]],
        at_us: int,
    ) -> None:
        """Say that a change is proposed; one of this name that stands is left as it is."""
        with self._telling() as say:
            if self._read(f"{_CHANGES} AND change_id = ?2", change_id):
                return
            say(
                "list_change.proposed",
                change_id,
                at_us,
                {
                    "market_profile": market_profile,
                    "prior_manifest_revision": prior_revision,
                    "membership_fingerprint": fingerprint,
                },
                {
                    "additions": sorted(additions),
                    "removals": sorted(removals),
                    "renamed": [list(one) for one in renamed],
                },
            )

    def approve(self, change_id: str, by: Mapping[str, object] | None, *, at_us: int) -> None:
        """Say that a change is approved, and by whom.

        Raises:
            ValueError: None of this name was proposed, or it is in force already.
        """
        still = self._settled()
        with self._telling() as say:
            change = still.one(change_id)
            if change is None or change.lifecycle not in {"PROPOSED", "ONBOARDING_IN_PROGRESS"}:
                raise ValueError("manifest transition cannot be approved")
            say("list_change.approved", change_id, at_us, {}, None if by is None else dict(by))

    def go(
        self,
        change_id: str,
        lifecycle: str,
        revision: str,
        *,
        at_us: int,
        beside: Callable[[Change, int], None] = lambda _change, _at_us: None,
    ) -> int:
        """Say that an approved change goes into force, before the workspace's own record moves.

        Args:
            lifecycle: What it is once it is in force.
            revision: The list that stands then.
            at_us: The hour of the change.
            beside: What else is told with it, whole or not at all.

        Returns:
            The hour the workspace's record is to bear: this one, or the next moment where the
            record bears it already.

        Raises:
            ValueError: None of this name was proposed, or it is not an approved one.
        """
        still = self._settled()
        with self._telling() as say:
            change = still.one(change_id)
            if change is None:
                raise ValueError("manifest transition does not exist")
            if change.lifecycle != "ONBOARDING_IN_PROGRESS":
                raise ValueError("manifest transition is not ready for activation")
            for one in still.in_force(change.market_profile):
                if one.going_us is not None:  # a stop left it unsaid; the record moves on now
                    still.came(one.change_id)
            hour = at_us + (still.changed().get(change.market_profile) == at_us)
            attrs = {"lifecycle": lifecycle, "manifest_revision": revision}
            say("list_change.going", change_id, hour, attrs)
            beside(change, hour)
        return hour

    def came(self, change_id: str) -> None:
        """Say that the change that was going into force is in force."""
        [(at_us, lifecycle, revision)] = self._read(
            "SELECT going_us, going_lifecycle, going_revision FROM list_change"
            " WHERE workspace_id = ?1 AND change_id = ?2",
            change_id,
        )
        with self._telling() as say:
            attrs = {"lifecycle": lifecycle, "manifest_revision": revision}
            say("list_change.in_force", change_id, at_us, attrs)

    def read(self, market_profile: str, reading: Reading) -> None:
        """Say what the source of a list gave; the same reading is told once."""
        with self._telling() as say:
            if self._read(
                "SELECT 1 FROM list_reading WHERE workspace_id = ?1 AND observation_hash = ?2",
                reading.observation_hash,
            ):
                return
            attrs = reading._asdict()
            del attrs["observed_us"]
            say("list_source.read", market_profile, reading.observed_us, attrs)

    def readings(self, market_profile: str, limit: int) -> list[Reading]:
        """What the source of a list gave last, the newest first."""
        rows = self._read(
            f"SELECT {', '.join(Reading._fields)} FROM list_reading"
            " WHERE workspace_id = ?1 AND market_profile = ?2 AND observed_us <= ?3"
            " ORDER BY observed_us DESC, observation_hash LIMIT ?4",
            *(market_profile, self.cutoff_us, limit),
        )
        return [Reading(*row) for row in rows]

    def keep_waiting(self, market_profile: str, waiting: Waiting | None, *, at_us: int) -> None:
        """Say which list waits, in place of an earlier one; None says that none does."""
        with self._telling() as say:
            stands = self.waiting(market_profile)
            if waiting is None:
                if stands is not None:
                    say("list_waiting.ended", market_profile, at_us, {})
            elif waiting != stands:
                same = stands is not None and stands.document == waiting.document
                say(
                    "list_waiting.kept",
                    market_profile,
                    at_us,
                    {"read_on": list(waiting.read_on), "settled": waiting.settled},
                    None if same else waiting.document,
                )

    def waiting(self, market_profile: str) -> Waiting | None:
        """The list that waits, if one does."""
        rows = self._read(
            "SELECT text, read_on, settled FROM list_waiting JOIN event_text ON seq = kept_seq"
            " WHERE workspace_id = ?1 AND market_profile = ?2",
            market_profile,
        )
        if not rows:
            return None
        document, read_on, settled = rows[0]
        return Waiting(json.loads(document), tuple(json.loads(read_on)), bool(settled))


__all__ = [
    "EVENTS",
    "Change",
    "ListChanges",
    "Reading",
    "Said",
    "Waiting",
    "as_it_stands",
]
