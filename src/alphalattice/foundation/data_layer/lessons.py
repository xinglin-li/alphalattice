"""A lesson as a thing of its own: what it says and is about, what later works found of it, and
how it stands.

A review's note says its lessons as sentences, and in the same unit each is one `lesson.recorded`
event: its id the event's, its subject the reviewed work, its text the sentence, its attributes the
note, its place in the note and the facts it cites. What it is about is `tag.added` on the lesson,
a kind and a name, any number of them; a kind is registered when it is first used.

What a later work finds of a lesson is one `lesson.found` event about it: `same` or `apart` by a
later lesson, `holds` or `fails` by a later lesson or work. How a lesson stands is worked out from
those events at each read (`standings`) and is stored nowhere.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from functools import cache
from typing import TYPE_CHECKING, Any, Final, NamedTuple

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer.chain import canonical
from alphalattice.foundation.data_layer.log import ATTRS_CHARACTERS, HostLog, LogSetEvent, define_in

if TYPE_CHECKING:
    import sqlite3

RECORDED: Final = "lesson.recorded"
FOUND: Final = "lesson.found"
FINDINGS: Final = ("same", "apart", "holds", "fails")
"""What a later work may find of a lesson: a later lesson says the `same`, or stands `apart` from
it after all; what the lesson says `holds` there, or `fails`."""
EARLIER: Final = 3
"""The most earlier lessons a new one is held against."""
_FOUND_DEFINITION: Final = (
    "A later work found something of a lesson: that a later lesson says the same or stands apart"
    " from it, or that it holds or fails. Its text says why.",
    {
        "work": False,
        "subject": "lesson",
        "required": ["found", "by", "goal"],
        "text": "required",
        "durable": False,
    },
)
_KINDS: Final = {
    "factor": "A factor the subject is about.",
    "source": "A source of data the subject is about.",
    "filing": "A kind of company filing the subject is about.",
    "request": "A standing request of the person's the subject is about.",
    "command": "A command of the product the subject is about: what its agent learned of its use.",
}
_KIND: Final = re.compile(r"[a-z][a-z_]{1,31}")
_NAME: Final = 120
_EPOCH: Final = datetime.fromtimestamp(0, UTC)


def _refuse(code: str, message: str) -> DataError:
    return DataError(message, code=f"experience.{code}")


def about(named: object) -> tuple[tuple[str, str], ...]:
    """What a lesson is about as its note names it, a list of `{"kind", "name"}`: each once, in
    order, an instrument's ticker in capitals; none is an answer. ValueError says what is wrong with
    it."""
    if not isinstance(named, list):
        raise ValueError("what a lesson is about is a list, each of it a kind and a name")
    found: dict[tuple[str, str], None] = {}
    for one in named:
        if not isinstance(one, dict) or set(one) != {"kind", "name"}:
            raise ValueError("what a lesson is about is a kind and a name")
        kind, name = one["kind"], one["name"]
        if not isinstance(kind, str) or _KIND.fullmatch(kind) is None:
            raise ValueError("a kind is one word in small letters, as instrument or factor")
        if not isinstance(name, str) or not 0 < len(name := " ".join(name.split())) <= _NAME:
            raise ValueError(f"a name has 1 to {_NAME} characters")
        found[kind, name.upper() if kind == "instrument" else name] = None
    return tuple(found)


def sentence(lesson: str | Mapping[str, Any]) -> tuple[str, list[str]]:
    """A decoded note's lesson: its sentence and the facts it cites."""
    return (lesson, []) if isinstance(lesson, str) else (lesson["lesson"], lesson["facts"])


# ---- how a lesson stands --------------------------------------------------------------------


class Standing(NamedTuple):
    """How a lesson stands by what later works found of it."""

    state: str = "unverified"
    """`broken` when the latest finding is that it fails; else `verified` when a later work found
    the same or that it holds; else `unverified`."""
    under: str | None = None
    """The earlier lesson it says the same as and is read under."""
    borne_out: int = 0
    """The later works, by goal, that found the same or that it holds."""


def standings(
    findings: Iterable[tuple[str, str]], known: Mapping[str, tuple[int, int]]
) -> dict[str, Standing]:
    """How each lesson of `known` stands, from the `lesson.found` about them in log order, each its
    lesson and its attributes. Lessons joined as the same are one: what is found of any is found of
    all, and they are read under the one `known` first. `apart` undoes the one join it names."""
    said: list[tuple[str, str, str, str | None]] = []
    for lesson, attrs in findings:
        a = json.loads(attrs)
        found, later = a["found"], a.get("lesson")
        if found == "apart":
            said = [one for one in said if (one[0], one[1], one[3]) != (lesson, "same", later)]
        else:
            said.append((lesson, found, a["goal"], later))
    beside: dict[str, set[str]] = {lesson: set() for lesson in known}
    for lesson, found, _, later in said:
        if found == "same" and later is not None:
            beside[lesson].add(later)
            beside[later].add(lesson)
    stands: dict[str, Standing] = {}
    for lesson in known:
        if lesson in stands:
            continue
        group, wait = {lesson}, [lesson]
        while wait:
            more = beside[wait.pop()] - group
            group |= more
            wait += more
        first = min(group, key=known.__getitem__)
        found_of = [(found, goal) for one, found, goal, _ in said if one in group]
        bore = {goal for found, goal in found_of if found != "fails"}
        broken = bool(found_of) and found_of[-1][0] == "fails"
        state = "broken" if broken else "verified" if bore else "unverified"
        for one in group:
            stands[one] = Standing(state, None if one == first else first, len(bore))
    return stands


# ---- writing ---------------------------------------------------------------------------------


def record(
    log: HostLog,
    con: sqlite3.Connection,
    note: tuple[int, str],
    subject: tuple[str, str],
    lessons: Sequence[str | Mapping[str, Any]],
    named: Sequence[tuple[tuple[str, str], ...]] = (),
    *,
    workspace: str,
    actor: tuple[str, str],
    occurred_us: int | None = None,
) -> list[str]:
    """Record each of a note's `lessons` in the note's unit, in their order, and what each is about
    (`named`, by its place); their ids. `note` is the review's seq and event id."""
    more = {"workspace": workspace, "actor": actor, "cause": note[0], "occurred_us": occurred_us}
    made: list[str] = []
    about: list[LogSetEvent] = []
    for place, lesson in enumerate(lessons):
        said, facts = sentence(lesson)
        attrs: dict[str, Any] = {"note": note[1], "place": place, "facts": facts}
        if len(canonical(attrs).decode()) > ATTRS_CHARACTERS:
            del attrs["facts"]  # too many for an event: the note has them all, at its place
        seq = log.record(RECORDED, subject, attrs, text=said, **more)
        ((lesson_id,),) = log.read("SELECT event_id FROM event WHERE seq = ?", (seq,))
        for kind, name in named[place] if place < len(named) else ():
            _kind(log, con, kind, workspace)
            tag = {"key": kind, "value": name}
            about.append(("tag.added", ("lesson", lesson_id), tag, workspace))
        made.append(lesson_id)
    log.record_set(about, actor=actor)
    return made


def _kind(log: HostLog, con: sqlite3.Connection, kind: str, workspace: str) -> None:
    known = "SELECT 1 FROM definition WHERE family = 'tag' AND name = ?"
    if not log.read(known, (kind,)):
        words = _KINDS.get(kind, "What the subject is about, by a word an agent gave it.")
        define_in(log, con, "tag", kind, words, {"values": None}, workspace=workspace)


_FINDINGS: Final = (
    "WITH RECURSIVE joined(earlier, later) AS MATERIALIZED (SELECT DISTINCT subject_id,"
    f" json_extract(attrs, '$.lesson') FROM event WHERE type = '{FOUND}'"
    " AND json_extract(attrs, '$.found') = 'same' AND (?2 IS NULL OR seq <= ?2)),"
    " reached(id) AS (SELECT value FROM json_each(?1) UNION SELECT CASE WHEN j.earlier = r.id"
    " THEN j.later ELSE j.earlier END FROM reached r JOIN joined j ON r.id IN (j.earlier, j.later))"
    " SELECT r.id, coalesce(n.seq, l.seq), l.seq, (SELECT json_group_array(json_array(f.seq,"
    f" f.attrs)) FROM event f WHERE f.type = '{FOUND}' AND f.subject_id = r.id"
    " AND (?2 IS NULL OR f.seq <= ?2)) FROM reached r JOIN event l ON l.event_id = r.id"
    " LEFT JOIN event n ON n.event_id = json_extract(l.attrs, '$.note')"
)
"""The lessons asked of and every one joined to them, each with when it was known and what was found
of it by a place in the log."""


def _stand(log: HostLog, lessons: Iterable[str], until: int | None = None) -> dict[str, Standing]:
    """How these lessons, and those joined to them, stood at a place in the log, else stand now."""
    known, found = {}, []
    for lesson, at, seq, findings in log.read(_FINDINGS, (json.dumps(list(lessons)), until)):
        known[lesson] = (at, seq)
        found += [(place, lesson, attrs) for place, attrs in json.loads(findings)]
    return standings([one[1:] for one in _counting(log, sorted(found), until)], known)


_RESULTS: Final = (
    "SELECT 'goal' AS kind, subject_id AS id, min(seq) AS seq FROM event"
    " WHERE type = 'goal.closed' AND subject_id IN (SELECT value FROM json_each(?1))"
    " AND json_extract(attrs, '$.state') = 'done' GROUP BY subject_id UNION ALL"
    " SELECT 'task', task_id, ended_seq FROM task WHERE lifecycle = 'SUCCEEDED'"
    " AND task_id IN (SELECT value FROM json_each(?1)) UNION ALL"
    " SELECT 'trial', trial_id, ended_seq FROM trial WHERE state = 'completed'"
    " AND trial_id IN (SELECT value FROM json_each(?1))"
)
"""Where in the log each of these works came to its result; one that came to none is not among
them. A goal's is its own end: its row is done from the first note on it, open or not."""


def _counting(
    log: HostLog, found: Iterable[tuple[int, str, str]], until: int | None = None
) -> list[tuple[int, str, str]]:
    """Those of these findings that count by a place in the log, else by now, in the order they came
    to count, each its place, its lesson and its attributes. A finding counts once the work that
    made it, or that taught the later lesson it names, ended with its result, and only where a
    session of that work recorded it; one from before the log said whose session it was is asked
    the first alone. `apart` takes back a join whoever says it."""
    said = [(place, lesson, attrs, json.loads(attrs)) for place, lesson, attrs in found]
    asked = sorted({a["by"]["id"] for _, _, _, a in said})
    ended = {(r["kind"], r["id"]): r["seq"] for r in log.read(_RESULTS, (json.dumps(asked),))}
    counted: list[tuple[int, int, str, str]] = []
    for place, lesson, attrs, a in said:
        at = ended.get((a["by"]["kind"], a["by"]["id"]))
        if a["found"] != "apart" and not a.get("own", True):
            continue
        if at is not None and (until is None or at <= until):
            counted.append((max(place, at), place, lesson, attrs))
    return [(place, lesson, attrs) for _, place, lesson, attrs in sorted(counted)]


_GOAL: Final = (
    "coalesce(CASE l.subject_kind WHEN 'goal' THEN l.subject_id"
    " WHEN 'task' THEN (SELECT goal_id FROM task_scope WHERE task_id = l.subject_id)"
    " WHEN 'trial' THEN (SELECT goal_id FROM trial_scope WHERE trial_id = l.subject_id)"
    " WHEN 'hypothesis' THEN (SELECT goal_id FROM hypothesis WHERE hypothesis_id = l.subject_id)"
    " END, '')"
)
_METHOD: Final = (
    "(SELECT m.name FROM trial t JOIN recipe r ON r.recipe_key = t.recipe_key"
    " JOIN definition_lineage m ON m.definition_id = r.method_id"
    " WHERE l.subject_kind = 'trial' AND t.trial_id = l.subject_id)"
)
_LESSON: Final = (
    "SELECT l.event_id, x.text, l.subject_kind, l.subject_id, coalesce(n.seq, l.seq) AS known,"
    f" l.seq, {_GOAL} AS goal, coalesce(n.recorded_us, l.recorded_us) AS recorded_us,"
    f" coalesce(json_extract(l.attrs, '$.method'), {_METHOD}) AS method"
    " FROM event l JOIN event_text x ON x.seq = l.seq"
    " LEFT JOIN event n ON n.event_id = json_extract(l.attrs, '$.note')"
    " LEFT JOIN workspace w ON w.workspace_id = l.workspace_id"
    " WHERE l.type = 'lesson.recorded' AND coalesce(w.status, '') <> 'deleted'"
)
"""Each lesson that can be read, with when it was known (its note's place in the log and moment, so
one taken over later is as old as its note), the goal of the work that taught it and the method it
tried."""
_WORK: Final = {
    "goal": "SELECT goal_id FROM goal WHERE goal_id = ?1 AND workspace_id = ?2",
    "task": "SELECT s.goal_id FROM task_scope s JOIN task t USING (task_id)"
    " WHERE s.task_id = ?1 AND t.workspace_id = ?2",
    "trial": "SELECT goal_id FROM trial_scope WHERE trial_id = ?1 AND workspace_id = ?2",
}


def record_finding(
    log: HostLog,
    lesson: str,
    found: str,
    by: tuple[str, str],
    why: str,
    *,
    workspace: str,
    actor: tuple[str, str],
    own: Callable[[str], bool] | None = None,
) -> dict[str, Any]:
    """Record what `by`, a later lesson, goal, task or trial of `workspace`, found of `lesson`, and
    how the lesson stands then. `own` says whether the call is from a session of the goal it names;
    a finding that does not count (`_counting`) is kept, and the answer says what it `waits_for`.
    Refused by name: a lesson the log does not hold, a word that needs a later lesson and has none,
    a work that is not on the log or has no goal, a goal that taught the lesson or began before it
    was known."""
    if found not in FINDINGS:
        raise _refuse("finding_unknown", f"a finding is one of {', '.join(FINDINGS)}")
    kind, unit = by
    if found in ("same", "apart") and kind != "lesson":
        raise _refuse("finding_needs_lesson", f"{found} is said of two lessons")
    with log.unit() as con:

        def read(one: str, code: str) -> sqlite3.Row:
            rows = log.read(f"{_LESSON} AND l.event_id = ?", (one,))
            if not rows:
                raise _refuse(code, f"no lesson {one} is on the log")
            return rows[0]

        of = read(lesson, "lesson_unknown")
        later = None
        if kind == "lesson":
            said_by = read(later := unit, "finding_work_unknown")
            kind, unit = said_by["subject_kind"], said_by["subject_id"]
        works = log.read(_WORK[kind], (unit, workspace))
        if not works or works[0][0] is None:
            raise _refuse("finding_work_unknown", f"{kind} {unit} is no goal's work here")
        goal = str(works[0][0])
        if goal == of["goal"]:
            raise _refuse("finding_by_its_author", "the work that taught a lesson cannot find it")
        ((began,),) = log.read("SELECT set_seq FROM goal WHERE goal_id = ?", (goal,))
        if began < of["known"]:
            raise _refuse("finding_not_later", f"goal {goal} began before the lesson was known")
        define_in(log, con, "event_type", FOUND, *_FOUND_DEFINITION, workspace=workspace)
        attrs = {"found": found, "by": {"kind": kind, "id": unit}, "goal": goal}
        attrs |= {} if later is None else {"lesson": later}
        attrs |= {} if own is None else {"own": own(goal)}
        subject = ("lesson", lesson)
        seq = log.record(FOUND, subject, attrs, text=why, workspace=workspace, actor=actor)
        ((made,),) = log.read("SELECT event_id FROM event WHERE seq = ?", (seq,))
        counts = bool(_counting(log, [(seq, lesson, json.dumps(attrs))]))
        return {
            "finding_id": made,
            "lesson_id": lesson,
            "waits_for": None if counts else "result" if attrs.get("own", True) else "session",
            **_stand(log, [lesson])[lesson]._asdict(),
        }


def set_about(
    log: HostLog,
    lesson: str,
    named: Sequence[tuple[str, str]],
    *,
    workspace: str,
    actor: tuple[str, str],
) -> dict[str, Any]:
    """Have `lesson` be about `named` and nothing else from now on: what it lacks is put on and
    what is wrong is taken off, in one unit. As `earlier` gives it, with what it is about."""
    with log.unit() as con:
        if not log.read(f"{_LESSON} AND l.event_id = ?", (lesson,)):
            raise _refuse("lesson_unknown", f"no lesson {lesson} is on the log")
        held = [(one["kind"], one["name"]) for one in _named(log, [lesson])[lesson]]
        for kind, _ in named:
            _kind(log, con, kind, workspace)
        for type_, ones in (
            ("tag.removed", [one for one in held if one not in named]),
            ("tag.added", [one for one in named if one not in held]),
        ):
            rows: list[LogSetEvent] = [
                (type_, ("lesson", lesson), {"key": kind, "value": name}, workspace)
                for kind, name in ones
            ]
            log.record_set(rows, actor=actor)
    (stands,) = earlier(log, [lesson])
    return stands | {"about": _named(log, [lesson])[lesson]}


_TAGGED: Final = (
    "SELECT subject_kind, subject_id, key_id, value, seq FROM tag"
    " WHERE subject_kind IN ('lesson', 'goal') AND (?2 IS NULL OR seq <= ?2)"
    " UNION SELECT r.subject_kind, r.subject_id, m.definition_id, json_extract(r.attrs, '$.value'),"
    " a.seq FROM event r JOIN definition_lineage m ON m.family = 'tag'"
    " AND m.name = json_extract(r.attrs, '$.key') JOIN event a ON a.seq = (SELECT max(e.seq)"
    " FROM event e WHERE e.subject_kind = r.subject_kind AND e.subject_id = r.subject_id"
    " AND e.seq <= ?2 AND e.type IN ('tag.added', 'tag.removed')"
    " AND json_extract(e.attrs, '$.key') = json_extract(r.attrs, '$.key')"
    " AND json_extract(e.attrs, '$.value') = json_extract(r.attrs, '$.value'))"
    " WHERE r.type = 'tag.removed' AND r.subject_kind IN ('lesson', 'goal') AND r.seq > ?2"
    " AND a.type = 'tag.added'"
)
"""What each lesson and goal was about at a place in the log (?2), one taken off since included;
with no place, what each is about now."""


def _named(
    log: HostLog, lessons: Sequence[str], until: int | None = None
) -> dict[str, list[dict[str, str]]]:
    """What each of `lessons` was about at a place in the log, else is about now."""
    about: dict[str, list[dict[str, str]]] = {lesson: [] for lesson in lessons}
    for lesson, kind, name in log.read(
        f"WITH tagged AS ({_TAGGED}) SELECT t.subject_id, m.name, t.value FROM json_each(?1) j"
        " JOIN tagged t ON t.subject_kind = 'lesson' AND t.subject_id = j.value"
        " JOIN definition_lineage m ON m.definition_id = t.key_id ORDER BY t.seq",
        (json.dumps(list(lessons)), until),
    ):
        about[lesson].append({"kind": kind, "name": name})
    return about


def of_commands(log: HostLog, until: int | None = None) -> frozenset[str]:
    """The lessons about a command of the product, at a place in the log or now: they are for the
    agents, whose openings are handed them, and stand on no page a person reads."""
    rows = log.read(
        f"WITH tagged AS ({_TAGGED}) SELECT DISTINCT t.subject_id FROM tagged t"
        " JOIN definition_lineage m ON m.definition_id = t.key_id"
        " WHERE t.subject_kind = 'lesson' AND m.name = 'command' AND ?1 IS NULL",
        (None, until),
    )
    return frozenset(str(row[0]) for row in rows)


def for_a_person(log: HostLog, said: Iterable[str]) -> list[str]:
    """Those of a work's lessons, by their sentences, that are not about a command."""
    words = (
        "SELECT x.text FROM json_each(?) j JOIN event l ON l.event_id = j.value"
        " JOIN event_text x ON x.seq = l.seq"
    )
    own = {row[0] for row in log.read(words, (json.dumps(sorted(of_commands(log))),))}
    return [one for one in said if one not in own]


def of_note(log: HostLog, note: int) -> list[str]:
    """The lessons the note at `note` said, in their order."""
    rows = log.read(
        "SELECT l.event_id FROM event n JOIN event l ON l.subject_kind = n.subject_kind"
        " AND l.subject_id = n.subject_id AND l.type = 'lesson.recorded' AND l.cause_seq = n.seq"
        " WHERE n.seq = ? ORDER BY l.seq",
        (note,),
    )
    return [str(row[0]) for row in rows]


def taught(
    log: HostLog, note: int, said: Sequence[str | Mapping[str, Any]]
) -> tuple[tuple[str, str], ...]:
    """What the note at `note` taught, as its lessons stand now: each in its words with its state,
    those borne out first and a broken one left out. `said` is the note's own list, which speaks
    for lessons not taken over yet."""
    return tuple((text, state) for _, text, state in _taught(log, note, said))


def _taught(
    log: HostLog, note: int, said: Sequence[str | Mapping[str, Any]]
) -> list[tuple[str, str, str]]:
    """What `taught` answers, each with its lesson's id first; one not taken over has none."""
    own = of_note(log, note)
    if not own:
        return [("", sentence(one)[0], Standing().state) for one in said]
    stands = _stand(log, own)
    texts = [(one, sentence(text)[0], stands[one]) for text, one in zip(said, own, strict=True)]
    texts.sort(key=lambda one: -one[2].borne_out)
    return [(one, text, how.state) for one, text, how in texts if how.state != "broken"]


def of_review(log: HostLog, experience: str, version: int) -> list[dict[str, Any]]:
    """What the review a recall found taught (`taught`), each with what it is about."""
    rows = log.read(
        "SELECT v.note_seq, x.text FROM experience_version v JOIN event_text x"
        " ON x.seq = v.note_seq WHERE v.experience_id = ? AND v.version = ?",
        (experience, version),
    )
    found = [one for note, text in rows for one in _taught(log, note, json.loads(text)["lessons"])]
    about = _named(log, [lesson for lesson, _, _ in found if lesson])
    return [
        {"lesson": text, "state": state, "about": about.get(lesson, [])}
        for lesson, text, state in found
    ]


_ALIKE: Final = (
    "WITH mine(key_id, value) AS (SELECT key_id, value FROM tag"
    " WHERE subject_kind = 'lesson' AND subject_id = ?1),"
    f" lesson AS ({_LESSON}),"
    " alike(lesson_id, shared) AS (SELECT t.subject_id, count(*) FROM tag t JOIN mine m"
    " ON m.key_id = t.key_id AND m.value = t.value WHERE t.subject_kind = 'lesson'"
    " AND t.subject_id <> ?1 GROUP BY t.subject_id)"
    " SELECT l.event_id, l.text FROM alike a JOIN lesson l ON l.event_id = a.lesson_id"
    " WHERE l.goal <> ?2 AND l.known < (SELECT set_seq FROM goal WHERE goal_id = ?2)"
    " ORDER BY a.shared DESC, l.known DESC, l.seq DESC"
)
"""The earlier lessons that share what a lesson is about, those that share most first, that the
goal which taught it may find something of."""


def earlier(log: HostLog, lesson_ids: Sequence[str]) -> list[dict[str, Any]]:
    """Each lesson as it was recorded, with at most `EARLIER` earlier ones that share what it is
    about, each with how it stands, for its author to say which word fits. Those that say the same
    are named once."""
    said, alike = {}, {}
    for lesson in lesson_ids:
        (own,) = log.read(f"{_LESSON} AND l.event_id = ?", (lesson,))
        said[lesson], alike[lesson] = own["text"], log.read(_ALIKE, (lesson, own["goal"]))
    stands = _stand(log, {one for rows in alike.values() for one, _ in rows})
    answer = []
    for lesson, rows in alike.items():
        near: dict[str, dict[str, Any]] = {}
        for one, text in rows:
            under = stands[one].under or one
            if under not in near or one == under:  # the first that said it, where it is one of them
                near[under] = {"lesson_id": one, "lesson": text, "state": stands[one].state}
        shown = list(near.values())[:EARLIER]
        answer.append({"lesson_id": lesson, "lesson": said[lesson], "earlier": shown})
    return answer


_NOT_TAKEN: Final = (
    "SELECT n.seq FROM event n JOIN event_text x ON x.seq = n.seq"
    " WHERE n.type = 'review.completed' AND json_type(x.text, '$.lessons[0]') IS NOT NULL"
    " AND NOT EXISTS (SELECT 1 FROM event l WHERE l.subject_kind = n.subject_kind"
    " AND l.subject_id = n.subject_id AND l.type = 'lesson.recorded'"
    " AND json_extract(l.attrs, '$.note') = n.event_id) AND NOT EXISTS (SELECT 1 FROM workspace w"
    " WHERE w.workspace_id = n.workspace_id AND w.status = 'deleted') ORDER BY n.seq"
)
"""The notes whose lessons are sentences alone, but for a deleted workspace's; one whose text was
forgotten has none."""

_NOT_TAKEN_ONE: Final = _NOT_TAKEN.replace(
    "SELECT n.seq",
    "SELECT n.event_id, n.subject_kind, n.subject_id, n.workspace_id, n.actor_kind,"
    " n.actor_id, n.occurred_us, x.text",
    1,
).replace(" ORDER BY n.seq", " AND n.seq = ?")


def take_over(log: HostLog) -> int:
    """Record the lessons of every note saved before a lesson stood by itself, a note a unit, each
    known by its note and place, so that a second run finds none; how many it recorded."""
    taken = 0
    for (seq,) in log.read(_NOT_TAKEN):
        with log.unit() as con:  # another Host may have taken it since
            rows = log.read(_NOT_TAKEN_ONE, (seq,))
            for note_id, kind, unit, workspace, actor_kind, actor_id, occurred_us, text in rows:
                written = json.loads(text)["lessons"]
                record(
                    log,
                    con,
                    (seq, note_id),
                    (kind, unit),
                    written,
                    workspace=workspace,
                    actor=(actor_kind, actor_id),
                    occurred_us=occurred_us,
                )
                taken += len(written)
    return taken


_SENTENCE: Final = (
    "SELECT l.event_id || ':' || s.key, CASE s.type WHEN 'text' THEN s.value"
    " ELSE json_extract(s.value, '$.lesson') END, l.subject_kind, l.subject_id, l.seq, s.key,"
    f" {_GOAL}, l.recorded_us, {_METHOD} FROM event l JOIN event_text x ON x.seq = l.seq"
    f" JOIN json_each(x.text, '$.lessons') s WHERE l.seq IN ({_NOT_TAKEN})"
)
"""A lesson not taken over yet, as `_LESSON` gives it once it is: by its note and place, for it has
no event to be named by."""
_NEAR: Final = (
    f"WITH lesson AS ({_LESSON} AND coalesce(n.seq, l.seq) <= ?2"
    f" UNION ALL SELECT * FROM ({_SENTENCE}) WHERE seq <= ?2),"
    f" tagged AS ({_TAGGED}),"
    " mine AS (SELECT t.key_id, t.value FROM tagged t JOIN lesson l ON l.event_id = t.subject_id"
    " WHERE t.subject_kind = 'lesson' AND l.goal = ?1"
    " UNION SELECT key_id, value FROM tagged WHERE subject_kind = 'goal' AND subject_id = ?1)"
    " SELECT * FROM lesson WHERE goal = ?1 OR method IN (SELECT m.name FROM trial t"
    " JOIN trial_scope s ON s.trial_id = t.trial_id JOIN recipe r ON r.recipe_key = t.recipe_key"
    " JOIN definition_lineage m ON m.definition_id = r.method_id"
    " WHERE s.goal_id = ?1 AND t.registered_seq <= ?2) OR event_id IN (SELECT t.subject_id"
    " FROM tagged t JOIN mine m ON m.key_id = t.key_id AND m.value = t.value"
    " WHERE t.subject_kind = 'lesson') ORDER BY goal = ?1 DESC, known DESC, seq DESC LIMIT ?3"
)
"""The lessons near a goal at a place in the log: its own, those of works that tried its methods and
those about what the goal or its own lessons were about then."""


def for_opening(
    log: HostLog, goal: str, *, cutoff_us: int | None, limit: int
) -> tuple[list[dict[str, Any]], int, int]:
    """The lessons an opening of `goal` shows as they stood at the cutoff, then how many it leaves
    out untested and how many as broken. A verified one is relied on: the goal's own first, then
    the most often borne out, then the newest. At most one unverified follows, to be tested. Those
    that say the same are read once, as the first of them whose words are kept. A saved note's
    sentence shows by the same rule before it is taken over, with no `lesson_id` yet."""
    cutoff = log.clock() if cutoff_us is None else cutoff_us
    ((until,),) = log.read(
        "SELECT coalesce(max(seq), 0) FROM event WHERE recorded_us <= ?", (cutoff,)
    )
    near = log.read(_NEAR, (goal, until, limit))
    if not near:
        return [], 0, 0
    said = {row["event_id"]: row for row in near}
    held = _stand(log, said, until)
    stands = dict.fromkeys(said, Standing()) | held  # nothing is found of a sentence yet
    groups: dict[str, list[sqlite3.Row]] = {stands[one].under or one: [] for one in said}
    others = f"{_LESSON} AND l.event_id IN (SELECT value FROM json_each(?))"
    joined = json.dumps([one for one in stands if one not in said])
    said |= {row["event_id"]: row for row in log.read(others, (joined,))}
    for one, row in said.items():
        if (group := groups.get(stands[one].under or one)) is not None:  # else set apart since
            group.append(row)
    whole = []
    for group in groups.values():
        first = min(group, key=lambda row: (row["known"], row["seq"]))
        own = any(row["goal"] == goal for row in group)
        whole.append((own, stands[first["event_id"]], first))
    kept = [one for one in whole if one[1].state != "broken"]
    kept.sort(
        key=lambda one: (
            one[1].state == "verified",
            one[0],
            one[1].borne_out,
            one[2]["known"],
            one[2]["seq"],
        ),
        reverse=True,
    )
    relied = sum(how.state == "verified" for _, how, _ in kept)
    first = kept[: relied + 1]
    named = _named(log, [row["event_id"] for _, _, row in first], until)
    shown = [
        {
            "lesson_id": row["event_id"] if row["event_id"] in held else None,
            "text": row["text"],
            "state": how.state,
            "borne_out": how.borne_out,
            "about": named[row["event_id"]],
            "goal_id": row["goal"] or None,
            "method": row["method"],
            "recorded_at": (_EPOCH + timedelta(microseconds=row["recorded_us"])).isoformat(),
        }
        for _, how, row in first
    ]
    return shown, len(kept) - len(shown), len(whole) - len(kept)


def by_themselves(log: HostLog, reviews: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Each recorded review (`experiences.recorded`) without its lessons, which an opening shows by
    themselves, taken over or not (`for_opening`). A mark on one taken over names it by its id."""
    held: dict[str, dict[int, str]] = {}
    for note, place, lesson in log.read(
        "SELECT json_extract(l.attrs, '$.note'), json_extract(l.attrs, '$.place'), l.event_id"
        " FROM event l JOIN json_each(?) n ON json_extract(n.value, '$.kind') = l.subject_kind"
        " AND json_extract(n.value, '$.id') = l.subject_id WHERE l.type = 'lesson.recorded'",
        (json.dumps([one["subject"] for one in reviews]),),
    ):
        held.setdefault(note, {})[place] = lesson
    shown = []
    for one in reviews:
        own = held.get(one["note_id"], {})
        named = {sentence(one["lessons"][place])[0]: lesson for place, lesson in own.items()}
        stale = [m | {"lesson": named.get(m["lesson"], m["lesson"])} for m in one["stale"]]
        shown.append(dict(one) | {"lessons": [], "stale": stale})
    return shown


# ---- everything a workspace's works taught, for the person who reads it ----------------------

PAGE: Final = 50
"""The lessons one page holds."""
STATES: Final = ("verified", "unverified", "broken")
_EVERY: Final = (
    "SELECT l.*, e.workspace_id AS workspace, e.occurred_us"
    f" FROM ({_LESSON} AND l.seq <= ?1) l JOIN event e ON e.seq = l.seq"
)
_FOUND_OF_EVERY: Final = (
    "SELECT f.seq, f.subject_id, f.attrs, f.occurred_us, x.text FROM event f"
    f" LEFT JOIN event_text x ON x.seq = f.seq WHERE f.type = '{FOUND}' AND f.seq <= ?"
    " ORDER BY f.seq"
)
_HANDED_WORKS: Final = (
    "SELECT j.value AS work, g.goal_id, e.occurred_us FROM goal g JOIN event e ON e.seq = g.set_seq"
    " JOIN json_each(e.attrs, '$.handed') j"
    " WHERE g.workspace_id = ?1 AND g.set_seq <= ?2 AND j.value IS NOT NULL ORDER BY g.set_seq DESC"
)
"""Each later goal of a workspace with each earlier work its opening was handed. The log keeps the
work and not the line, so nothing here says that a lesson was used."""


class Learned(NamedTuple):
    """What a workspace's works taught, as of one place in the log."""

    until: int
    counts: dict[str, int]
    """How many lessons there are, and how many of these stand in each state."""
    works: list[str]
    """The works that taught them, the last to teach first."""
    handed: list[str]
    """The later works whose opening was handed one of `works`, the newest first."""
    rows: list[dict[str, Any]]
    after: str | None
    """Where the next page begins, None at the end; it holds `until`, so a lesson recorded
    meanwhile moves no page."""


def place(after: str) -> tuple[int, str]:
    """The place in the log a page was read at, and what it ended on, as its `after` says them."""
    at, _, last = after.partition(":")
    if not (at.isascii() and at.isdigit() and last):
        raise _refuse("lesson_cursor_invalid", "the page asked for begins at no lesson")
    return int(at), last


_Group = tuple[Standing, Sequence[Mapping[str, Any]]]
"""Lessons that are read as one, the first of them first, and how they stand."""


def _ordered(groups: Iterable[_Group], states: Sequence[str]) -> list[_Group]:
    """Those in these `states`: what a later work bore out first, then the newest, an undated one
    last."""
    shown = [one for one in groups if one[0].state in states]
    return sorted(shown, key=lambda one: (STATES.index(one[0].state), _newest(one[1][0])))


def _paged(
    shown: Sequence[_Group], begin: str | None, limit: int
) -> tuple[Sequence[_Group], str | None]:
    """The page after the lesson `begin`, and the lesson it ends on where another follows."""
    ids = [group[0]["event_id"] for _, group in shown]
    if begin is not None and begin not in ids:
        raise _refuse("lesson_cursor_invalid", "the page asked for begins at no lesson")
    start = 0 if begin is None else ids.index(begin) + 1
    end = start + limit
    return shown[start:end], ids[end - 1] if end < len(ids) else None


def learned(
    log: HostLog,
    workspace: str,
    *,
    seen: Callable[[str], bool] = lambda _work: True,
    heard: Callable[[str], bool] = lambda _work: True,
    states: Sequence[str] = STATES[:2],
    until: int | None = None,
    begin: str | None = None,
    opened: str | None = None,
    limit: int = PAGE,
) -> tuple[Learned, dict[str, Any] | None]:
    """The lessons of `workspace` in these `states`, a page after the lesson `begin`: those a later
    work bore out first, then the newest, an undated one last. Lessons joined as the same are one
    row, read as the first of them. It is read as of a place in the log, `until`, else of now
    (`place` gives both of a page's `after`). A lesson about a command, and one whose work is not
    `seen` at that place, is its agent's alone: it is in no row and no number, and neither is what
    it or such a work found of another. Nor is what a work found that is not `heard` here. With it,
    the one lesson `opened`, whichever page holds it, else the first.

    Raises:
        DataError: `begin` ends no page, `until` is no place yet, or `opened` no lesson they see.
    """
    ((now,),) = log.read("SELECT coalesce(max(seq), 0) FROM event")
    until = now if until is None else until
    if until > now:
        raise _refuse("lesson_cursor_invalid", "the page asked for is of no place in the log yet")
    own, shown = of_commands(log, until), cache(seen)
    known = {
        row["event_id"]: dict(row)
        for row in log.read(_EVERY, (until,))
        if row["event_id"] not in own
    }

    def read(lesson: str | None) -> bool:
        return lesson is None or (lesson in known and shown(_work(known[lesson])))

    of = {
        row["seq"]: row
        for row in log.read(_FOUND_OF_EVERY, (until,))
        if read(row["subject_id"])
        and shown((said := json.loads(row["attrs"]))["goal"])
        and heard(said["goal"])
        and read(said.get("lesson"))
    }
    counted = _counting(log, ((seq, r["subject_id"], r["attrs"]) for seq, r in of.items()), until)
    found = [of[seq] for seq, _, _ in counted]
    stands = standings(
        [(row["subject_id"], row["attrs"]) for row in found],
        {lesson: (row["known"], row["seq"]) for lesson, row in known.items()},
    )
    groups: dict[str, list[dict[str, Any]]] = {}
    for lesson, row in sorted(known.items(), key=lambda one: (one[1]["known"], one[1]["seq"])):
        if row["workspace"] == workspace and read(lesson):
            groups.setdefault(stands[lesson].under or lesson, []).append(row)
    taught = sorted((row for group in groups.values() for row in group), key=_newest)
    works = list(dict.fromkeys(_work(row) for row in taught))
    handed: dict[str, list[sqlite3.Row]] = {work: [] for work in works}
    later: dict[str, None] = {}
    for row in log.read(_HANDED_WORKS, (workspace, until)):
        if row["work"] in handed and shown(row["goal_id"]):
            handed[row["work"]].append(row)
            later[row["goal_id"]] = None
    counts = {state: sum(stands[one].state == state for one in groups) for state in STATES}
    whole = [(stands[first], group) for first, group in groups.items()]
    page, last = _paged(_ordered(whole, states), begin, limit)
    named = _named(log, [group[0]["event_id"] for _, group in page], until)
    rows = [_row_of(how, group, named[group[0]["event_id"]]) for how, group in page]
    one = None
    if opened is None and begin is None and page:
        opened = page[0][1][0]["event_id"]
    if opened is not None:
        held = next((x for x in whole if any(row["event_id"] == opened for row in x[1])), None)
        if held is None:
            raise _refuse("lesson_unknown", f"no lesson {opened} is on the log")
        about = _named(log, [held[1][0]["event_id"]], until)
        one = _row_of(*held, about[held[1][0]["event_id"]]) | _history(
            held[1], known, found, handed
        )
    end = None if last is None else f"{until}:{last}"
    counts["lessons"] = len(groups)
    return Learned(until, counts, works, list(later), rows, end), one


def _work(row: Mapping[str, Any]) -> str:
    """The work that taught a lesson, as an opening is handed it: its goal, else itself."""
    return str(row["goal"] or row["subject_id"])


def day(us: int) -> str | None:
    """When something happened; None for what an earlier release kept without its day."""
    return None if us <= 0 else (_EPOCH + timedelta(microseconds=us)).isoformat()


def _newest(row: Mapping[str, Any]) -> tuple[bool, int, int]:
    return row["occurred_us"] <= 0, -row["occurred_us"], -row["seq"]


def _row_of(
    how: Standing, group: Sequence[Mapping[str, Any]], about: list[dict[str, str]]
) -> dict[str, Any]:
    first = group[0]
    return {
        "id": first["event_id"],
        "said": first["text"],
        "state": how.state,
        "borne_out": how.borne_out,
        "same": len(group),
        "about": about,
        "work": _work(first),
        "at": day(first["occurred_us"]),
    }


def _history(
    group: Sequence[Mapping[str, Any]],
    known: Mapping[str, Mapping[str, Any]],
    found: Sequence[sqlite3.Row],
    handed: Mapping[str, Sequence[sqlite3.Row]],
) -> dict[str, Any]:
    """What later works found of a lesson and of those joined to it, the newest first, and the later
    works that were handed one that taught it."""
    ids, told = {row["event_id"] for row in group}, []
    for row in reversed(found):
        if row["subject_id"] in ids:
            said = json.loads(row["attrs"])
            later = known.get(said.get("lesson", ""))
            told.append(
                {
                    "found": said["found"],
                    "work": said["goal"],
                    "at": day(row["occurred_us"]),
                    "why": row["text"],
                    "lesson": None if later is None else later["text"],
                }
            )
    after = {row["goal_id"]: row for one in group for row in handed.get(_work(one), ())}
    return {
        "found": told,
        "handed": [
            {"work": goal, "at": day(row["occurred_us"])}
            for goal, row in sorted(after.items(), key=lambda one: -one[1]["occurred_us"])
        ],
    }
