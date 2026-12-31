"""The goals of an earlier release brought to the log: the folder each workspace kept them in.

Each file becomes the event that says the same (`data_layer.goal_record`): a revision by its own
bytes, an entry of who did what at its own place, a session's last binding, the first answer to a
receipt, and the goal a committee or a review's thread stands under. A committee's seed, and a text
that holds a key, go to the private store alone. A used yes of before the Door joins the Door's
own. The log's second telling of a goal, `goal.set`, stands where it was told; an ended goal whose
end the log does not hold is told now.

After an old backup is restored beside a newer data root the log knows some of it already. What it
has of a goal or a Task is where the folder's began; what the folder tells beyond that is told, and
where the two part the folder is refused by name.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final, NamedTuple
from uuid import UUID, uuid5

import pyarrow as pa
import pyarrow.compute as pc

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.product_host.publication.goals import found_by, revision_attrs, verified
from alphalattice.foundation.data_layer import private_store
from alphalattice.foundation.data_layer.admit import text_secret
from alphalattice.foundation.data_layer.chain import canonical, digest, id_of_row
from alphalattice.foundation.data_layer.goal_files import FOLDER, GoalFolder
from alphalattice.foundation.data_layer.goal_record import (
    BOUND,
    ENTERED,
    EVENTS,
    FILED,
    PLACED,
    REVISED,
    UPDATE_ENTERED,
    Writing,
    session_key,
)
from alphalattice.foundation.data_layer.log import uuid7
from alphalattice.foundation.data_layer.store_move import Digest, MovedFamily, Moving
from alphalattice.interface.local_application import goal_history
from alphalattice.interface.local_application.goals import (
    Goal,
    GoalDeclaration,
    GoalDirection,
    GoalSession,
    declaration_hash,
)
from alphalattice.kernel.config import AGENT_HOSTS
from alphalattice.kernel.door import DECISIONS_DATABASE, Decisions

if TYPE_CHECKING:
    from alphalattice.foundation.data_layer.log import HostLog

NAME: Final = "goals"
HOME: Final = f"artifacts/{FOLDER.as_posix()}/"
_NAMESPACE: Final = UUID("8f1d6c63-3c3e-4f5f-9f0e-5c4b2a7e8d10")
"""The namespace of a goal id opened before the declaration index: uuid5 over the declaration
and its opener."""
_WITHHELD_TITLE: Final = "Goal details withheld"


class Row(NamedTuple):
    """One file as the event it becomes."""

    type: str
    subject: str
    attrs: str
    text: str | None
    """None where the event has none, and where it is withheld."""
    withheld: str | None
    """The digest of a text that holds a key, which the private store keeps."""
    occurred_us: int
    actor: str


def moved_family() -> MovedFamily:
    """The folder, as a family of the move."""
    return MovedFamily(NAME, (HOME,), _carry, _proof, _take, on_log=True)


def _folder(moving: Moving) -> GoalFolder:
    return GoalFolder(moving.home / HOME)


def _revisions(folder: GoalFolder, goal_id: str) -> list[tuple[Goal, str]]:
    """A goal's revisions with their bytes, the first one first."""
    held, found = folder.head(goal_id), list[tuple[Goal, str]]()
    while held is not None:
        goal = verified(held)
        found.append((goal, held.text))
        held = None if goal.parent_hash is None else folder.revision(goal.parent_hash)
        if held is None and goal.parent_hash is not None:
            raise ValueError(f"goal {goal_id} names a revision its folder does not hold")
    return found[::-1]


def _declared(folder: GoalFolder) -> dict[str, str]:
    """The declaration each goal was opened by, by the goal's id."""
    index = folder.files("declarations", "v1")
    return {json.loads(one.text)["goal_id"]: one.name for one in index if one.name != "upgraded"}


def _opener(folder: GoalFolder, first: Goal) -> str | None:
    """The declaration of a goal opened before the index: that of the one candidate (its submitter,
    or an agent's session its record or a binding names) whose id it has. None for an id that was
    supplied."""
    goal_id = str(first.goal_id)
    named = [(one.get("agent_vendor"), one.get("agent_session")) for one in folder.entries(goal_id)]
    named += [
        (vendor, one.name)
        for vendor in folder.folders("sessions")
        for one in folder.files("sessions", vendor)
        if json.loads(one.text)["goal_id"] == goal_id
    ]
    candidates: list[object] = [first.submitted_by]
    candidates += [
        GoalSession(vendor=vendor, session_id=session).model_dump(mode="json")
        for vendor, session in named
        if vendor in AGENT_HOSTS and isinstance(session, str)
    ]
    return next(
        (
            declaration_hash(first.declaration, one)
            for one in candidates
            if _opened_id(first.declaration, one) == first.goal_id
        ),
        None,
    )


def _opened_id(declaration: GoalDeclaration, opener: object) -> UUID:
    opened = {"declaration": declaration.model_dump(mode="json"), "opened_by": opener}
    return uuid5(_NAMESPACE, canonical_hash(opened))


def _row(
    type_: str,
    subject: str,
    attrs: Mapping[str, object],
    occurred_us: int,
    text: str | None = None,
    actor: str = "",
) -> Row:
    apart = digest(text.encode()) if text is not None and text_secret(text) else None
    said = {**attrs, "withheld": True} if apart is not None else attrs
    kept = None if apart is not None else text
    return Row(type_, subject, canonical(said).decode(), kept, apart, occurred_us, actor)


def _rows(folder: GoalFolder) -> Iterator[Row]:
    """The folder's files as events, in the order the log is to have them. A file that says no hour
    takes that of the one before it, or of the goal it names: two data roots that take one folder in
    tell the same."""
    declared, opened = _declared(folder), dict[str, int]()
    for goal_id in folder.goals():
        for goal, text in _revisions(folder, goal_id):
            attrs = revision_attrs(goal)
            if goal.revision == 1 and (key := declared.get(goal_id) or _opener(folder, goal)):
                attrs["declared"] = key
            if text_secret(goal.declaration.title):
                attrs["title"] = _WITHHELD_TITLE
            at = _hour(goal.recorded_at)
            opened.setdefault(goal_id, at)
            yield _row(REVISED, goal_id, attrs, at, text, goal.submitted_by)
    first = min(opened.values(), default=0)
    for ledger in folder.folders("attribution"):
        type_, at = ENTERED if ledger in opened else UPDATE_ENTERED, opened.get(ledger, first)
        for one in folder.files("attribution", ledger):
            entry = json.loads(one.text)
            if (said := _said_at(entry)) is not None:
                at = _hour(datetime.fromisoformat(said))
            yield _row(type_, ledger, {"place": int(one.name), **found_by(entry)}, at, one.text)
    for vendor in folder.folders("sessions"):
        for one in folder.files("sessions", vendor):
            goal_id = json.loads(one.text)["goal_id"]
            at = opened.get(goal_id, first)
            yield _row(BOUND, session_key(vendor, one.name), {"goal": goal_id}, at)
    for type_, kind in ((FILED, "events"), (PLACED, "committees")):
        for one in folder.files(kind):
            said_of = {name: v for name, v in json.loads(one.text).items() if name != "seed"}
            yield _row(type_, one.name, said_of, opened.get(str(said_of["goal_id"]), first))


def _said_at(entry: Mapping[str, Any]) -> str | None:
    """The hour an entry says it is of."""
    message = entry.get("committee_message") or {}
    said = entry.get("recorded_at") or entry.get("at") or message.get("at")
    return None if said is None else str(said)


def _hour(at: datetime) -> int:
    return round(at.timestamp() * 1e6)


def _carry(moving: Moving) -> None:
    rows = [canonical(list(row)).decode() for row in _rows(_folder(moving))]
    moving.keep(NAME, pa.table({"row": pa.array(rows, pa.large_string())}))


def _laid(moving: Moving) -> list[Row]:
    kept = moving.kept(NAME).column("row").combine_chunks()
    documents = pc.binary_join(
        pa.LargeListArray.from_arrays([0, len(kept)], kept), pa.scalar(",", pa.large_string())
    )[0].as_py()
    return [Row(*row) for row in json.loads(f"[{documents}]")]


def _digest(said: Iterable[Sequence[object]]) -> Digest:
    """What parts say together, in any order."""
    each = sorted(canonical(list(one)).decode() for one in said)
    return len(each), digest("\n".join(each).encode())


def _in_files(folder: GoalFolder) -> Iterator[tuple[object, ...]]:
    """What the folder says, file by file."""
    for goal_id in (goals := folder.goals()):
        held = folder.head(goal_id)
        assert held is not None
        yield "head", goal_id, held.goal_hash
        for goal, text in _revisions(folder, goal_id):
            yield "revision", goal_id, goal.goal_hash, digest(text.encode())
    for goal_id, key in _declared(folder).items():
        if goal_id in goals:  # one whose opening was cut short is a declaration of nothing
            yield "declaration", key, goal_id
    for ledger in folder.folders("attribution"):
        for one in folder.files("attribution", ledger):
            yield "entry", ledger, int(one.name), digest(one.text.encode())
    for vendor in folder.folders("sessions"):
        for one in folder.files("sessions", vendor):
            yield "session", f"{vendor}/{one.name}", json.loads(one.text)
    for kind in ("events", "committees"):
        for one in folder.files(kind):
            said = json.loads(one.text)
            yield kind, one.name, {name: value for name, value in said.items() if name != "seed"}


def _in_events(rows: Iterable[Row], indexed: frozenset[str]) -> Iterator[tuple[object, ...]]:
    """What the events laid down say of the same."""
    heads: dict[str, str] = {}
    for row in rows:
        attrs = json.loads(row.attrs)
        text = row.withheld or ("" if row.text is None else digest(row.text.encode()))
        if row.type == REVISED:
            heads[row.subject] = attrs["goal_hash"]
            yield "revision", row.subject, attrs["goal_hash"], text
            if attrs.get("declared") in indexed:
                yield "declaration", attrs["declared"], row.subject
        elif row.type in {ENTERED, UPDATE_ENTERED}:
            yield "entry", row.subject, attrs["place"], text
        elif row.type == BOUND:
            yield "session", row.subject, {"goal_id": attrs["goal"]}
        else:
            yield "events" if row.type == FILED else "committees", row.subject, attrs
    for goal_id, goal_hash in heads.items():
        yield "head", goal_id, goal_hash


def _proof(moving: Moving) -> Iterator[tuple[Digest, Digest]]:
    """What the files say, and what their events do."""
    folder = _folder(moving)
    indexed = frozenset(_declared(folder).values())
    yield _digest(_in_files(folder)), _digest(_in_events(_laid(moving), indexed))


def _take(moving: Moving) -> None:
    """Tell the log in one unit what it lacks of the folder, its private texts kept first."""
    folder, workspace = _folder(moving), moving.workspace_id
    numbers, told = Counter[tuple[str, str]](), list[tuple[Row, UUID]]()
    for row in _laid(moving):
        one = (row.type, row.subject)
        numbers[one] += 1
        told.append((row, id_of_row(workspace, *one, numbers[one])))
    private = _private(folder, told)
    _meets_no_other(moving, private)
    if not moving.port().in_block:  # what is only tried out leaves nothing
        _keep_private(moving, private)
    log = moving.port().log
    with log.unit() as connection:
        writing, known = Writing(log, connection, workspace), _known(log, workspace)
        for row, event_id in told:
            # The folder has one binding a session, the last; any the log has is as new.
            if (held := next(known.get((row.type, row.subject), iter(())), None)) is not None:
                _same(moving, row, held)
                continue
            writing.tell(
                *(row.type, row.subject, json.loads(row.attrs)),
                text=row.text,
                actor=goal_history.actor_of(row.actor) if row.actor else ("host", "host"),
                occurred_us=row.occurred_us,
                event_id=str(event_id),
                trace=event_id.hex,
            )
        endings = _endings(writing)
        for goal_id in folder.goals():
            goal = _revisions(folder, goal_id)[-1][0]
            if goal.state != "OPEN":
                ending = endings.get((goal_id, goal.goal_hash), goal_history.Ending())
                goal_history.closed(goal, ending, moved=(log, workspace))


_KNOWN: Final = (
    "SELECT e.type, e.subject_id, e.event_id, e.attrs, t.text"
    " FROM event e LEFT JOIN event_text t USING (seq)"
    " WHERE e.type IN (SELECT value FROM json_each(?)) AND +e.workspace_id = ? ORDER BY e.seq"
)

type _Event = tuple[str, dict[str, Any], str | None]


def _known(log: HostLog, workspace: str) -> dict[tuple[str, str], Iterator[_Event]]:
    """What the log has of the workspace's goals, by kind and subject, the first told first."""
    found = defaultdict[tuple[str, str], list[_Event]](list)
    for type_, subject, event, attrs, text in log.read(_KNOWN, (json.dumps([*EVENTS]), workspace)):
        found[type_, subject].append((event, json.loads(attrs), text))
    return {one: iter(events) for one, events in found.items()}


def _same(moving: Moving, row: Row, held: _Event) -> None:
    """Refuse a folder that parts from what the log has.

    Raises:
        ValueError: They say another thing at the same place.
    """
    event, attrs, text = held
    if row.type == BOUND:
        return
    mine = json.loads(row.attrs)
    if row.type == REVISED:
        same = attrs["goal_hash"] == mine["goal_hash"]
    elif row.type not in {ENTERED, UPDATE_ENTERED}:
        same = attrs == mine
    elif row.withheld is None:
        same = text == row.text
    else:
        kept = private_store.kept(
            moving.port().root, moving.workspace_id, private_store.WITHHELD, event
        )
        same = kept is not None and digest(kept.encode()) == row.withheld
    if not same:
        raise ValueError(
            f"{row.type} of {row.subject} parts from the workspace's folder: the log has another"
            " one in its place"
        )


class _Private(NamedTuple):
    """What the folder says that no event may hold."""

    kept: Mapping[str, Mapping[str, str]]
    """The committees' seeds and the texts that hold a key, by kind and name."""
    used: Mapping[str, dict[str, Any]]
    """The used yeses of before the Door, by key."""


def _private(folder: GoalFolder, told: Iterable[tuple[Row, UUID]]) -> _Private:
    seeds = {one.name: json.loads(one.text)["seed"] for one in folder.files("committees")}
    withheld = {str(event_id): _text(folder, row) for row, event_id in told if row.withheld}
    return _Private(
        {private_store.SEED: seeds, private_store.WITHHELD: withheld},
        {one.name: json.loads(one.text) for one in folder.files("relays")},
    )


def _meets_no_other(moving: Moving, private: _Private) -> None:
    """Refuse a private value where another stands under its name, by the name and never a value.

    Raises:
        ValueError: Another stands there; nothing is written, and both stay where they are.
    """
    root, workspace = moving.port().root, moving.workspace_id
    decisions = _decisions(moving)
    stand = [
        (kind, name, value, private_store.kept(root, workspace, kind, name))
        for kind, values in private.kept.items()
        for name, value in values.items()
    ] + [("used_yes", key, used, decisions.relay(key)) for key, used in private.used.items()]
    for kind, name, value, there in stand:
        if there not in (None, value):
            raise ValueError(
                f"{kind} {name} parts from the workspace's folder: this computer has another one"
                " in its place"
            )


def _keep_private(moving: Moving, private: _Private) -> None:
    """Keep the seeds and the texts that hold a key where no read and no backup finds them, and
    the used yeses of before the Door among the Door's."""
    for kind, values in private.kept.items():
        private_store.keep(moving.port().root, moving.workspace_id, kind, values)
    decisions = _decisions(moving)
    for key, used in private.used.items():
        operation = str(used.get("operation", "relay"))
        activation = operation.endswith(("_ACTIVATE", "_DEACTIVATE"))
        decisions.hold_relay(key, operation, used, activation=activation)


def _decisions(moving: Moving) -> Decisions:
    return Decisions(moving.home / DECISIONS_DATABASE, lambda: UUID(uuid7()))


def _text(folder: GoalFolder, row: Row) -> str:
    """A withheld text, as its file has it."""
    attrs = json.loads(row.attrs)
    if row.type == REVISED:
        held = folder.revision(attrs["goal_hash"])
        assert held is not None
        return held.text
    entries = folder.files("attribution", row.subject)
    return next(one.text for one in entries if int(one.name) == attrs["place"])


def _endings(writing: Writing) -> dict[tuple[str, str], goal_history.Ending]:
    """Who ended each goal and what they said of its directions, by the goal and its last revision,
    where a Host prepared an end and stopped before the log had it."""
    known = "SELECT 1 FROM sqlite_schema WHERE name = 'goal_end_pending'"
    if writing.connection.execute(known).fetchone() is None:
        return {}
    said = defaultdict[tuple[str, str], dict[str, GoalDirection]](dict)
    for goal, revision, direction, followed, why in writing.log.read(
        "SELECT goal_id, revision, direction_id, followed, why FROM goal_direction_pending"
        " WHERE workspace_id = ? ORDER BY position",
        (writing.workspace_id,),
    ):
        answer = GoalDirection(direction=direction, followed=bool(followed), why=why)
        said[goal, revision][direction] = answer
    ended = {
        (goal, revision): (host, model)
        for goal, revision, host, model in writing.log.read(
            "SELECT goal_id, revision, host, model FROM goal_end_pending WHERE workspace_id = ?",
            (writing.workspace_id,),
        )
    }
    return {
        one: goal_history.Ending(*ended.get(one, (None, None)), said.get(one, {}))
        for one in ended.keys() | said.keys()
    }


__all__ = ["HOME", "NAME", "moved_family"]
