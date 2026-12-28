"""A set of versions on the log: up to `MOST` files named together before any of them runs.

`enter_set` writes the whole of it as one transaction, on the disk when it returns: the order the
versions were named in, each one's bytes and what it varies, the one idea and the chance they are
tried under, and a try for each. A version its check refused stands there with the check's code
and has no try, since it saw no price. The set is known by its goal and its versions' bytes
(`key_of`), in whatever order they are named.

The bar its versions are held to counts the whole of it, and is `history_file_tries`' own
(`HELD_TO`). A set ended before all of it ran (`end_set`) is read as it stood then: what comes to
one of its versions later belongs to the set that ran it."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Final, NamedTuple

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import project
from alphalattice.foundation.data_layer.chain import canonical
from alphalattice.foundation.data_layer.history_file_research import BEGUN, begun_by
from alphalattice.foundation.data_layer.history_file_results import TryResult, try_result
from alphalattice.foundation.data_layer.history_file_tries import (
    BACKUP_FILE_COUNT,
    HELD_TO,
    METHOD,
    SET_ENDED,
    SET_ENTERED,
    FileEntry,
    compared_in,
    enter_in,
    require_goal,
    require_room,
)
from alphalattice.foundation.data_layer.log import HostLog, define_in
from alphalattice.kernel.identity import blake3_digest

MOST: Final = 30
"""The most versions one set holds."""
_SUBJECT: Final = "strategy_set"
_KINDS: Final[Mapping[str, tuple[str, Mapping[str, Any]]]] = {
    SET_ENTERED: (
        "A set of a file's versions was named whole, before the first of them ran.",
        {"required": ["goal", "key", "label", "chance", "valid_to", "tries"], "text": "required"},
    ),
    SET_ENDED: (
        "A set of versions was ended before all of them had a result: how many had begun.",
        {"required": ["ran", "of"], "text": "none"},
    ),
}
_SETS: Final = (
    "SELECT json_group_array(json_object('set_id', s.subject_id, 'entered_us', s.recorded_us,"
    " 'attrs', json(s.attrs), 'text', json(x.text), 'ended_seq',"
    " (SELECT min(e.seq) FROM event e WHERE e.type = '" + SET_ENDED + "'"
    " AND e.subject_id = s.subject_id), 'ended',"
    " (SELECT json(e.attrs) FROM event e WHERE e.type = '" + SET_ENDED + "'"
    " AND e.subject_id = s.subject_id ORDER BY e.seq LIMIT 1)) ORDER BY s.seq DESC)"
    " FROM event s JOIN event_text x ON x.seq = s.seq"
    " WHERE s.type = '" + SET_ENTERED + "' AND s.workspace_id = ? AND "
)
_RAN: Final = (
    "SELECT json_group_array(json_object('trial', t.trial_id, 'state', t.state,"
    " 'label', json_extract(t.context, '$.label'),"
    " 'began_seq', b.seq, 'began_us', b.recorded_us,"
    " 'ended_seq', e.seq, 'ended_us', e.recorded_us,"
    " 'of_set', json_extract(b.attrs, '$.set'),"
    f" 'held_to', {HELD_TO},"
    f" 'files_from_backup', {BACKUP_FILE_COUNT.format(trial='t.trial_id')}))"
    " FROM trial t LEFT JOIN event b ON b.type = 'trial'"
    " AND b.subject_id = t.trial_id AND b.phase = 'started'"
    " LEFT JOIN event e ON e.seq = t.ended_seq"
    " WHERE t.trial_id IN (SELECT value FROM json_each(?))"
)


@dataclass(frozen=True, slots=True)
class Version:
    """One version as it is named: what is entered for it, or why its check refused it."""

    name: str
    """Its file's name in the workspace."""
    file: str
    varies: Mapping[str, str]
    """Each line it sets apart from the others, with its value there."""
    entry: FileEntry | None
    source: str | None = None
    """The bytes it was copied from: its parent, where they are of the set and nothing else is."""
    refused: Mapping[str, str] | None = None
    """The check's `code`, with what was wrong and what to change."""


class SetVersion(NamedTuple):
    """One version as the log holds it."""

    name: str
    file: str
    varies: Mapping[str, str]
    trial: str | None
    refused: Mapping[str, str] | None


class StandingSet(NamedTuple):
    """A set as it was entered."""

    set_id: str
    entered_us: int
    goal: str | None
    key: str
    label: str
    idea: str
    chance: float
    valid_to: str
    """The last session its versions were asked to be judged through."""
    versions: tuple[SetVersion, ...]
    ended: Mapping[str, int] | None = None
    """How many `ran` `of` how many by the time it was ended; None where it was not."""
    ended_seq: int | None = None

    @property
    def tries(self) -> tuple[str, ...]:
        """The try of each version that has one."""
        return tuple(one.trial for one in self.versions if one.trial is not None)


class VersionRan(NamedTuple):
    """Where a version's try stands."""

    state: str
    began_us: int | None
    ended_us: int | None
    of_set: str | None
    """The set it began under; None for one judged by itself."""
    files_then: int | None
    """How many files its bar counts; None until it has begun."""
    files_now: int
    """How many it counts today, never fewer."""
    result: TryResult | None
    label: str | None = None
    """What its author called it."""


def key_of(goal: str | None, files: Collection[str]) -> str:
    """What a set is known by: its goal and its versions' bytes."""
    key: str = blake3_digest(canonical([goal, sorted(set(files))]))
    return key


def enter_set(
    log: HostLog,
    workspace: str,
    set_id: str,
    versions: Sequence[Version],
    *,
    goal: str | None,
    label: str,
    idea: str,
    chance: float,
    valid_to: str,
    scripts: tuple[str | None, str, int] | None = None,
    actor: tuple[str, str],
) -> None:
    """Enter a set whole, each version under its own try or the one that stands for its bytes, in
    one write that is on the disk when this returns. One entered already is left as it is. What an
    agent said its `scripts` compared (`FileEntry.scripts`) counts from here, before any of it
    starts, so that the bar of each version holds it."""
    if not 1 <= len(versions) <= MOST:
        raise DataError(f"a set holds 1 to {MOST} versions", code="data_layer.file_entry_invalid")
    for one in versions:
        if one.entry is not None:
            require_room(one.entry)
    by_file, tries = {one.file: one for one in versions}, dict[str, str]()
    with log.unit(durable=True) as con:
        require_goal(con, workspace, goal)
        if _found(con, workspace, "s.subject_id = ?", set_id):
            return

        def entered(one: Version) -> str | None:
            """The try of a version, that of the file it was copied from before it."""
            if one.entry is None or one.file in tries:
                return tries.get(one.file)
            parent, source = one.entry.parent, by_file.get(one.source or "")
            if parent is None and source is not None:
                parent = entered(source)
            entry = replace(one.entry, parent=parent)
            made = enter_in(log, con, workspace, entry, of_a_set=True, actor=actor)
            return tries.setdefault(one.file, made.trial_id)

        attrs = {
            "goal": goal,
            "key": key_of(goal, by_file),
            "label": label,
            "chance": chance,
            "valid_to": valid_to,
            "tries": [entered(one) for one in versions],
        }
        if scripts is not None and tries:
            compared_in(log, con, workspace, next(iter(tries.values())), scripts, actor=actor)
        named = [
            {"name": one.name, "file": one.file, "varies": dict(one.varies)}
            | ({} if one.refused is None else {"refused": dict(one.refused)})
            for one in versions
        ]
        text = json.dumps({"idea": idea, "versions": named}, ensure_ascii=False)
        _record(log, con, SET_ENTERED, workspace, set_id, attrs, text=text, actor=actor)


def end_set(log: HostLog, workspace: str, set_id: str, *, actor: tuple[str, str]) -> None:
    """End a set before all of it ran: the versions that never began count for nothing from here
    on, and those that began keep their bar. One that has ended, whole or not, and one never
    entered, is left as it is."""
    with log.unit(durable=True) as con:
        one = next(iter(_found(con, workspace, "s.subject_id = ?", set_id)), None)
        rows = [] if one is None else _stand(con, one.tries)
        if one is not None and one.ended is None and not all(row["ended_seq"] for row in rows):
            came = {"ran": sum(row["began_seq"] is not None for row in rows), "of": len(rows)}
            _record(log, con, SET_ENDED, workspace, set_id, came, actor=actor)


def read_set(log: HostLog, workspace: str, set_id: str) -> StandingSet | None:
    """A set by its id; None where the workspace entered none."""
    with log.reading() as con:
        return next(iter(_found(con, workspace, "s.subject_id = ?", set_id)), None)


def newest_set(log: HostLog, workspace: str, key: str) -> StandingSet | None:
    """The set last entered of these versions for this goal (`key_of`); None where none was."""
    with log.reading() as con:
        found = _found(con, workspace, "json_extract(s.attrs, '$.key') = ?", key)
        return next(iter(found), None)


def sets_of(log: HostLog, workspace: str, goal: str | None) -> list[StandingSet]:
    """The sets a goal's research entered, the last first; those entered for none for no goal."""
    with log.reading() as con:
        return _found(con, workspace, "json_extract(s.attrs, '$.goal') IS ?", goal)


def ran(log: HostLog, sets: Sequence[StandingSet]) -> dict[str, dict[str, VersionRan]]:
    """Where the try of each version of these sets stands, by its set: as of the end of one that
    was ended. All of them are one read."""
    with log.reading() as con:
        method = project.lineage(con, "method", METHOD)
        begun = begun_by(json.loads(con.execute(BEGUN, (method,)).fetchone()[0]))
        now = begun(con.execute("SELECT ifnull(max(seq), 0) FROM event").fetchone()[0])
        rows = {row["trial"]: row for row in _stand(con, {t for one in sets for t in one.tries})}

        def stood(row: Mapping[str, Any], until: int | None) -> VersionRan:
            def by_then(seq: int | None) -> bool:
                return seq is not None and (until is None or seq < until)

            began, ended = by_then(row["began_seq"]), by_then(row["ended_seq"])
            origin = row["files_from_backup"] if began else None
            files = origin or row["held_to"] or begun(row["began_seq"]) if began else None
            return VersionRan(
                state=row["state"] if ended else "running" if began else "registered",
                began_us=row["began_us"] if began else None,
                ended_us=row["ended_us"] if ended else None,
                of_set=row["of_set"] if began else None,
                files_then=files,
                files_now=origin or max(now, files or 0),
                result=try_result(con, row["trial"]) if ended else None,
                label=row["label"],
            )

        return {
            one.set_id: {trial: stood(rows[trial], one.ended_seq) for trial in one.tries}
            for one in sets
        }


def ends_by(set_id: str, tries: Mapping[str, VersionRan], now_us: float) -> float | None:
    """When the last version ends if each takes what those that ran under this set took so far;
    None before one of them has ended."""
    own = [one for one in tries.values() if one.of_set == set_id]
    took = [one.ended_us - one.began_us for one in own if one.ended_us and one.began_us]
    if not took:
        return None
    pace = sum(took) / len(took)
    begun = [now_us - one.began_us for one in own if one.began_us and one.ended_us is None]
    waits = sum(one.began_us is None for one in tries.values())
    return now_us + waits * pace + sum(max(0.0, pace - spent) for spent in begun)


def _stand(con: sqlite3.Connection, tries: Collection[str]) -> list[dict[str, Any]]:
    """Where each of these tries stands and what it is counted as of, as one document."""
    held: list[dict[str, Any]] = json.loads(
        con.execute(_RAN, (json.dumps(list(tries)),)).fetchone()[0]
    )
    return held


def _found(
    con: sqlite3.Connection, workspace: str, which: str, value: str | None
) -> list[StandingSet]:
    held = json.loads(con.execute(_SETS + which, (workspace, value)).fetchone()[0])
    return [_read(row) for row in held]


def _read(row: Mapping[str, Any]) -> StandingSet:
    entered, said = row["attrs"], row["text"]
    return StandingSet(
        set_id=row["set_id"],
        entered_us=row["entered_us"],
        ended_seq=row["ended_seq"],
        **{name: entered[name] for name in ("goal", "key", "label", "chance", "valid_to")},
        idea=said["idea"],
        versions=tuple(
            SetVersion(
                one["name"], one["file"], one["varies"], entered["tries"][at], one.get("refused")
            )
            for at, one in enumerate(said["versions"])
        ),
        ended=row["ended"],
    )


def _record(
    log: HostLog,
    con: sqlite3.Connection,
    kind: str,
    workspace: str,
    set_id: str,
    attrs: Mapping[str, Any],
    *,
    text: str | None = None,
    actor: tuple[str, str],
) -> None:
    said, spec = _KINDS[kind]
    spec = {"work": False, "subject": _SUBJECT, "durable": True} | dict(spec)
    define_in(log, con, "event_type", kind, said, spec, workspace=workspace)
    log.record(kind, (_SUBJECT, set_id), attrs, text=text, workspace=workspace, actor=actor)


__all__ = [
    "MOST",
    "SetVersion",
    "StandingSet",
    "Version",
    "VersionRan",
    "end_set",
    "ends_by",
    "enter_set",
    "key_of",
    "newest_set",
    "ran",
    "read_set",
    "sets_of",
]
