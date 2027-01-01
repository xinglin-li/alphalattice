"""A review's note and the experience the Host makes of it (doc 09, how an experience is written).

An agent's note on a trial, a task or a goal (its hypothesis, method, conclusion and lessons) is
one `review.completed` event: its text the note, its attributes the verdict and the run's
aggregates, read in the same unit from the spans of its traces (tokens, cost and seconds) and, for
a trial, its headline measures' place in their approach's spread. Its projection closes what it
reviews; an ended trial with no note awaits review.

Off the agent's path, `render_pending` renders each note with its metadata into one markdown body,
kept forever as blobs/<hex> of its BLAKE3, and records `experience.recorded` under an experience_id
the Host mints once. Version 1 makes the experience and replaces its layer's one before; a new
`RENDERER_VERSION` renders every experience again as its next version, the id unchanged.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Iterator, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal, NamedTuple
from uuid import uuid4

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.workspace_runtime.verified_facts import verified_file_digest
from alphalattice.foundation.data_layer import lessons as standing
from alphalattice.foundation.data_layer.chain import canonical, digest
from alphalattice.foundation.data_layer.log import HostLog, LogSetEvent, uuid7
from alphalattice.foundation.data_layer.root import make_body_directory, publish_body
from alphalattice.kernel.identity import blake3_hex, seal_bytes

if TYPE_CHECKING:
    import sqlite3

RENDERER_VERSION: Final = 2
"""The renderer's release: a change to `render`'s output takes the next number."""
LAYERS: Final = ("trial", "task", "goal")
VERDICTS: Final = ("success", "failure", "inconclusive")
PLACES: Final = 16
"""The most headline measures a trial's note places in their spread."""
_ENDED: Final = "phase IN ('completed', 'failed', 'cancelled')"
_EPOCH: Final = datetime.fromtimestamp(0, UTC)


def _refuse(code: str, message: str) -> DataError:
    return DataError(message, code=f"experience.{code}")


class NoteIncomplete(DataError):
    """A note did not supply an admitted value for one of its keys."""

    def __init__(self, key: str, message: str) -> None:
        """Carry the note key alongside the stable refusal code."""
        super().__init__(message, code="experience.note_incomplete")
        self.key = key


def note_text(
    hypothesis: str, method: str, conclusion: str, lessons: list[str | dict[str, Any]]
) -> str:
    """A note's one text form; refused by name unless each part is said. A lesson is a sentence,
    uncited, or `{"lesson": <sentence>, "facts": [<id>, ...], "about": [{"kind", "name"}, ...]}`,
    either left out: the facts it was learned from by their identities on the log (an event's
    `event_id` or an artifact's `artifact_id`), and what it is about, which the lesson's own record
    holds (`about`) and the note does not."""
    parts = {"hypothesis": hypothesis, "method": method, "conclusion": conclusion}
    for key, part in parts.items():
        if not isinstance(part, str) or not part.strip():
            raise NoteIncomplete(key, f"a note needs a sentence for {key}")
    if not isinstance(lessons, list):
        raise NoteIncomplete("lessons", "a note needs a list of lessons")
    return canonical(parts | {"lessons": [_lesson(v) for v in lessons]}).decode()


def _lesson(lesson: object) -> str | dict[str, Any]:
    """A lesson as its note keeps it: an uncited sentence as itself (so a note citing nothing reads
    as it always has), a cited one with its facts once each, sorted."""
    if isinstance(lesson, str) and lesson.strip():
        return lesson
    if not (
        isinstance(lesson, dict)
        and {"lesson"} < set(lesson) <= {"lesson", "facts", "about"}
        and isinstance(lesson["lesson"], str)
        and lesson["lesson"].strip()
    ):
        raise NoteIncomplete(
            "lessons", "each lesson is a sentence, or one with its facts or what it is about"
        )
    said = lesson["lesson"]
    if "facts" not in lesson:
        return said
    facts = lesson["facts"]
    if (
        not isinstance(facts, list)
        or not facts
        or any(not isinstance(f, str) or not f.strip() for f in facts)
    ):
        raise NoteIncomplete("lessons", "a cited lesson names its facts as a list of ids")
    return {"lesson": said, "facts": sorted(set(facts))}


def about(lessons: Sequence[object]) -> list[tuple[tuple[str, str], ...]]:
    """What each of a note's lessons is about, by its place; nothing for one that names nothing."""
    try:
        return [
            standing.about(one["about"]) if isinstance(one, dict) and "about" in one else ()
            for one in lessons
        ]
    except ValueError as error:
        raise NoteIncomplete("lessons", str(error)) from None


def cited(written: Mapping[str, Any]) -> list[str]:
    """The fact identities a decoded note's lessons cite, once each, sorted."""
    lessons = written.get("lessons", [])
    return sorted({f for lesson in lessons if isinstance(lesson, dict) for f in lesson["facts"]})


_FACTS: Final = (
    "SELECT c.value, 'event', e.type, e.occurred_us FROM json_each(?1) c"
    " JOIN event e ON e.event_id = c.value"
    " UNION ALL SELECT c.value, 'artifact', a.meaning, e.occurred_us FROM json_each(?1) c"
    " JOIN artifact a ON a.artifact_id = c.value JOIN event e ON e.seq = a.produced_seq"
)
"""Each cited fact on the log, by its id: an event, or an artifact with the event that made it."""
_STANDING: Final = (
    f"WITH f(fact, kind, said, occurred_us) AS ({_FACTS}),"
    " w(fact, workspace) AS (SELECT f.fact, coalesce(said.workspace_id, made.workspace_id) FROM f"
    " LEFT JOIN event said ON f.kind = 'event' AND said.event_id = f.fact"
    " LEFT JOIN artifact a ON f.kind = 'artifact' AND a.artifact_id = f.fact"
    " LEFT JOIN event made ON made.seq = a.produced_seq)"
    " SELECT w.fact, coalesce((SELECT b.type = 'artifact.collected' FROM event b"
    " WHERE b.subject_kind = 'artifact' AND b.subject_id = w.fact AND b.recorded_us <= ?2"
    " AND b.type IN ('artifact.collected', 'artifact.restored') ORDER BY b.seq DESC LIMIT 1), 0),"
    " (SELECT json_extract(m.attrs, '$.status') FROM event m"
    " WHERE m.type = 'workspace.status_changed' AND m.subject_kind = 'workspace'"
    " AND m.subject_id = w.workspace AND m.recorded_us <= ?2"
    " ORDER BY json_extract(m.attrs, '$.status') = 'deleted' AND json_extract(m.attrs,"
    " '$.plan_hash') IS NOT NULL DESC, m.seq DESC LIMIT 1) FROM w"
)
"""The facts and their workspace and collection status as they stood at the cutoff."""

_READ_REVIEW: Final = (
    "SELECT v.experience_id, v.version, n.event_id AS note_id, n.subject_kind, n.subject_id,"
    " n.workspace_id, n.occurred_us, n.recorded_us, x.text,"
    " json_extract(n.attrs, '$.verdict') AS verdict,"
    " CASE n.subject_kind WHEN 'goal' THEN n.subject_id"
    " WHEN 'task' THEN task.goal_id WHEN 'trial' THEN trial.goal_id END AS goal_id,"
    " t.hypothesis_id, v.recorded_seq, published.recorded_us AS published_us,"
    " replaced.recorded_us AS replaced_us"
    " FROM experience_version v JOIN experience_made m USING (experience_id)"
    " JOIN event published ON published.seq = v.recorded_seq"
    " JOIN event n ON n.seq = v.note_seq JOIN event_text x ON x.seq = n.seq"
    " LEFT JOIN event replaced ON replaced.seq = m.replaced_seq"
    " LEFT JOIN task_scope task ON n.subject_kind = 'task' AND task.task_id = n.subject_id"
    " LEFT JOIN trial_scope trial ON n.subject_kind = 'trial' AND trial.trial_id = n.subject_id"
    " LEFT JOIN trial t ON t.trial_id = trial.trial_id"
)


def recorded(
    log: HostLog,
    *,
    workspace: str | None,
    cutoff_us: int | None = None,
    goal: str | None = None,
    related: tuple[str, ...] = (),
    method: str | None = None,
    hypothesis: str | None = None,
    limit: int | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Read the latest render of each unreplaced review in the selected scope at the cutoff."""
    cutoff = log.clock() if cutoff_us is None else cutoff_us
    rows = log.read(
        f"WITH review AS ({_READ_REVIEW}), latest AS ("
        " SELECT *, row_number() OVER (PARTITION BY experience_id ORDER BY version DESC) AS rank"
        " FROM review WHERE published_us <= ?1 AND recorded_us <= ?1"
        " AND (replaced_us IS NULL OR replaced_us > ?1)"
        " AND (?2 IS NULL OR workspace_id = ?2)"
        " AND (?3 IS NULL OR goal_id = ?3 OR goal_id IN (SELECT value FROM json_each(?4)))"
        " AND (?5 IS NULL OR hypothesis_id = ?5)"
        " AND (?6 IS NULL OR json_extract(text, '$.method') = ?6))"
        " SELECT *, count(*) OVER () AS total FROM latest WHERE rank = 1"
        " ORDER BY goal_id IS ?3 DESC, recorded_seq DESC LIMIT ?7",
        (
            cutoff,
            workspace,
            goal,
            json.dumps(related),
            hypothesis,
            method,
            -1 if limit is None else limit,
        ),
    )
    return list(_review_records(log, rows, _notes(rows), cutoff).values()), rows[0][
        "total"
    ] if rows else 0


def recalled(
    log: HostLog, pairs: list[tuple[str, int]], cutoff_us: int
) -> dict[str, dict[str, Any]]:
    """Read the versions selected by recall, including replacements when recall asks for them, each
    with the three sentences of its review as one text (`said`)."""
    rows = log.read(
        f"WITH review AS ({_READ_REVIEW}) SELECT r.* FROM json_each(?) j JOIN review r"
        " ON r.experience_id = json_extract(j.value, '$[0]')"
        " AND r.version = json_extract(j.value, '$[1]')",
        (json.dumps(pairs),),
    )
    notes = _notes(rows)
    return {
        key: found
        | {"said": ". ".join(notes[key][part] for part in ("hypothesis", "method", "conclusion"))}
        for key, found in _review_records(log, rows, notes, cutoff_us).items()
    }


def _notes(rows: Sequence[sqlite3.Row]) -> dict[str, dict[str, Any]]:
    """What each review says, by its experience."""
    return {row["experience_id"]: json.loads(row["text"]) for row in rows}


def _review_records(
    log: HostLog,
    rows: Sequence[sqlite3.Row],
    notes: Mapping[str, dict[str, Any]],
    cutoff_us: int,
) -> dict[str, dict[str, Any]]:
    if not rows:
        return {}
    facts = sorted({fact for written in notes.values() for fact in cited(written)})
    standing = {row[0]: row[1:] for row in log.read(_STANDING, (json.dumps(facts), cutoff_us))}
    found = {}
    for row in rows:
        key = row["experience_id"]
        written = notes[key]
        marks = [
            {"fact": fact, "mark": mark, "lesson": lesson["lesson"]}
            for lesson in written["lessons"]
            if isinstance(lesson, dict)
            for fact in lesson["facts"]
            if (mark := _fact_mark(standing.get(fact))) is not None
        ]
        if row["replaced_us"] is not None and row["replaced_us"] <= cutoff_us:
            marks.append({"fact": key, "mark": "experience_replaced", "lesson": None})
        found[key] = {
            "experience_id": key,
            "version": row["version"],
            "note_id": row["note_id"],
            "subject": {"kind": row["subject_kind"], "id": row["subject_id"]},
            "workspace_id": row["workspace_id"],
            "goal_id": row["goal_id"],
            "verdict": row["verdict"],
            "conclusion": written["conclusion"],
            "lessons": written["lessons"],
            "facts": cited(written),
            "standing": "STALE" if marks else "CURRENT",
            "stale": marks,
            "recorded_at": (_EPOCH + timedelta(microseconds=row["recorded_us"])).isoformat(),
            "occurred_us": row["occurred_us"],
        }
    return found


def _fact_mark(standing: tuple[Any, ...] | None) -> str | None:
    if standing is None:
        return "fact_unresolved"
    collected, status = standing
    if collected:
        return "fact_collected"
    return f"workspace_{status}" if status in ("missing", "deleted") else None


_UNRESOLVED: Final = (
    "SELECT c.value FROM json_each(?1) c WHERE NOT EXISTS (SELECT 1 FROM event e"
    " WHERE e.event_id = c.value AND (e.workspace_id IS ?2 OR e.workspace_id IS NULL))"
    " AND NOT EXISTS (SELECT 1 FROM artifact a JOIN event e ON e.seq = a.produced_seq"
    " WHERE a.artifact_id = c.value AND (e.workspace_id IS ?2 OR e.workspace_id IS NULL))"
    " ORDER BY 1 LIMIT 1"
)
"""The first cited id that is no event or artifact of the workspace, nor one recorded for every
workspace."""


def record_note(
    log: HostLog,
    layer: str,
    unit: str,
    verdict: str,
    text: str,
    *,
    workspace: str,
    actor: tuple[str, str],
    trials: list[str] | None = None,
    named: Sequence[tuple[tuple[str, str], ...]] = (),
) -> int:
    """Record a review's note with its run's aggregates as one event, and each of its lessons as
    one of its own with what it is about (`named`, by its place), in one unit; returns the note's
    seq.
    Refused by name for an unknown layer, verdict or unit, and (by the projection) a trial or task
    that has not ended. A review task's note names the trials it reviewed (`trials`), which its
    experience names in turn. A lesson's cited fact must be an event or artifact of `workspace`,
    or one recorded for every workspace, else the note is refused by name."""
    if layer not in LAYERS:
        raise _refuse("layer_unknown", f"a note reviews a {', '.join(LAYERS)}")
    if verdict not in VERDICTS:
        raise _refuse("verdict_unknown", f"a verdict is one of {', '.join(VERDICTS)}")
    if trials is not None and (
        not isinstance(trials, list) or not trials or any(not isinstance(t, str) for t in trials)
    ):
        raise _refuse("trials_malformed", "a review names its trials as a list of trial ids")
    with log.unit() as con:
        cites = json.dumps(cited(json.loads(text)))
        unresolved = con.execute(_UNRESOLVED, (cites, workspace)).fetchone()
        if unresolved is not None:
            raise _refuse(
                "fact_unresolved", f"a lesson cites {unresolved[0]}, no fact of this workspace"
            )
        run = aggregates(con, layer, unit)
        attrs = {
            "verdict": verdict,
            **{key: value for key, value in run.items() if value is not None},
        }
        attrs |= {"trials": sorted(set(trials))} if trials else {}
        seq = log.record(
            "review.completed", (layer, unit), attrs, text=text, workspace=workspace, actor=actor
        )
        ((note_id,),) = log.read("SELECT event_id FROM event WHERE seq = ?", (seq,))
        said, by = json.loads(text)["lessons"], (layer, unit)
        standing.record(log, con, (seq, note_id), by, said, named, workspace=workspace, actor=actor)
        return seq


def reported(amount: int | float | None) -> int | float | Literal["not reported"]:
    """Say whether the run reported this measure, preserving a measured zero."""
    return "not reported" if amount is None else amount


def aggregates(con: Any, layer: str, unit: str) -> dict[str, Any]:
    """The run a note reviews, summed over the spans of its traces: tokens, cost and seconds (each
    trace's first start to its last end), and for a trial its headline measures' place."""
    traces = _traces(con, layer, unit)
    marks = ",".join("?" * len(traces))
    row = con.execute(
        "SELECT sum(CAST(json_extract(attrs, '$.\"gen_ai.usage.input_tokens\"')"
        " AS INTEGER)), sum(CAST(json_extract(attrs,"
        " '$.\"gen_ai.usage.output_tokens\"') AS INTEGER)),"
        " sum(json_extract(attrs, '$.cost_usd'))"
        f" FROM event WHERE trace_id IN ({marks}) AND {_ENDED}",
        traces,
    ).fetchone()
    spans = con.execute(
        "SELECT max(occurred_us) - min(started_us) FROM event"
        f" WHERE trace_id IN ({marks}) AND {_ENDED}"
        " GROUP BY trace_id",
        traces,
    ).fetchall()
    found = {
        "gen_ai.usage.input_tokens": row[0],
        "gen_ai.usage.output_tokens": row[1],
        "cost_usd": None if row[2] is None else round(float(row[2]), 6),
        "seconds": round(sum(span[0] or 0 for span in spans) / 1e6, 6),
    }
    return found | ({"place": _place(con, unit)} if layer == "trial" else {})


def _traces(con: Any, layer: str, unit: str) -> list[str]:
    """The traces a reviewed unit ran in: a trial's run, a task's, a goal's tasks' and trials'."""
    if layer == "trial":
        sql = (
            "SELECT e.trace_id FROM trial t JOIN event e ON e.seq = t.ended_seq"
            " WHERE t.trial_id = ?"
        )
        known = "SELECT 1 FROM trial WHERE trial_id = ?"
    elif layer == "task":
        sql = known = "SELECT trace_id FROM task WHERE task_id = ?"
    else:
        sql = (
            "SELECT t.trace_id FROM task t JOIN task_scope s USING (task_id) WHERE s.goal_id = ?1"
            " UNION SELECT e.trace_id FROM trial t JOIN trial_scope s USING (trial_id)"
            " JOIN event e ON e.seq = t.ended_seq WHERE s.goal_id = ?1"
        )
        known = "SELECT 1 FROM goal WHERE goal_id = ?"
    if con.execute(known, (unit,)).fetchone() is None:
        raise _refuse("unit_unknown", f"no {layer} {unit} is on the log")
    return [row[0] for row in con.execute(sql, (unit,)).fetchall()]


def _place(con: Any, trial: str) -> list[dict[str, Any]]:
    """Where a trial's headline measures (whole-artifact ones) fall in its recipe's spread: the
    trials it is read against and its z-score, None while the spread has no width."""
    rows = con.execute(
        "SELECT l.name, m.metric_version, m.value, count(o.value), avg(o.value),"
        " avg(o.value * o.value)"
        " FROM trial t JOIN measure m ON m.artifact_id = t.result_artifact AND m.dims = '{}'"
        " JOIN definition_lineage l ON l.definition_id = m.metric_id"
        " JOIN trial ot ON ot.recipe_key = t.recipe_key"
        " JOIN measure o ON o.artifact_id = ot.result_artifact AND o.metric_id = m.metric_id"
        " AND o.metric_version = m.metric_version AND o.dims = '{}'"
        " WHERE t.trial_id = ? AND m.value IS NOT NULL"
        " GROUP BY m.metric_id, m.metric_version ORDER BY l.name, m.metric_version LIMIT ?",
        (trial, PLACES),
    ).fetchall()
    placed = []
    for metric, version, value, n, mean, square in rows:
        variance = (square - mean * mean) * n / (n - 1) if n > 1 else 0.0
        sd = math.sqrt(max(variance, 0.0))
        z = round((value - mean) / sd, 6) if sd > 1e-12 else None
        placed.append({"metric": metric, "version": version, "n": n, "z": z})
    return placed


_NAMED: Final = "# Experience of "
"""What a rendered review begins with: the lines that name it, before its first part."""


def without_ids(passage: str) -> str:
    """A passage of a rendered review without the lines that name it, its ids, its time and its
    cost; one that is only those lines is left as it is."""
    if not passage.startswith(_NAMED):
        return passage
    return passage.partition("\n## ")[2] or passage


def render(
    note: Mapping[str, Any],
    written: Mapping[str, Any],
    facts: Mapping[str, tuple[Any, ...]] | None = None,
) -> bytes:
    """One experience's markdown: the decoded note (`written`) under its metadata, each lesson
    beside the facts it cites (`facts`: each cited id's kind, its type or meaning and when it
    happened, or that the log does not hold it) or marked uncited. `note` is the review event's
    row with its layer's scope; the same note always renders the same bytes."""
    attrs = json.loads(note["attrs"])
    known = datetime.fromtimestamp(note["occurred_us"] / 1e6, UTC).isoformat()
    input_tokens = reported(attrs.get("gen_ai.usage.input_tokens"))
    output_tokens = reported(attrs.get("gen_ai.usage.output_tokens"))
    cost = reported(attrs.get("cost_usd"))
    lines = [
        f"{_NAMED}{note['subject_kind']} {note['subject_id']}",
        "",
        f"- Verdict: {attrs['verdict']}",
        f"- Workspace: {note['workspace_id']}",
        f"- Goal: {note['goal_id'] or 'none'}",
        f"- Task: {note['task_id'] or 'none'}",
        f"- Known: {known}",
        f"- Reviewed by: {note['actor_kind']} {note['actor_id']}",
        f"- Run: {attrs['seconds']} s, {input_tokens} tokens in, {output_tokens} out, {cost} USD",
    ]
    for place in attrs.get("place", []):
        z = "no spread yet" if place["z"] is None else f"z {place['z']}"
        lines.append(
            f"- Place: {place['metric']} v{place['version']}, {z} among {place['n']} trials"
        )
    for title, key in (
        ("Hypothesis", "hypothesis"),
        ("Method", "method"),
        ("Conclusion", "conclusion"),
    ):
        lines += ["", f"## {title}", "", written[key]]
    lines += ["", "## Lessons", ""]
    for lesson in written["lessons"]:
        if isinstance(lesson, str):
            lines.append(f"- {lesson} (uncited)")
            continue
        lines.append(f"- {lesson['lesson']}")
        for fact in lesson["facts"]:
            if fact not in (facts or {}):  # named, never a stop for every later rendering
                lines.append(f"  - Fact: {fact}, not on the log")
                continue
            kind, said, occurred = (facts or {})[fact]
            when = datetime.fromtimestamp(occurred / 1e6, UTC).isoformat()
            lines.append(f"  - Fact: {kind} {fact}, {said}, {when}")
    if not written["lessons"]:
        lines.append("None recorded.")
    return ("\n".join(lines) + "\n").encode()


_UNRENDERED: Final = (
    "SELECT e.seq, NULL AS experience_id, 0 AS version FROM event e"
    " WHERE e.type = 'review.completed' AND e.subject_kind IN ('trial', 'task', 'goal')"
    " AND NOT EXISTS (SELECT 1 FROM experience_version v WHERE v.note_seq = e.seq)"
)
_REFRESH: Final = (
    "SELECT min(note_seq), experience_id, max(version) FROM experience_version"
    " GROUP BY experience_id HAVING max(renderer_version) < ?"
)
_LATEST: Final = (
    "SELECT v.note_seq, v.experience_id, v.version, v.body, v.renderer_version < ?"
    " FROM experience_version v JOIN event_text x ON x.seq = v.note_seq WHERE v.version ="
    " (SELECT max(o.version) FROM experience_version o WHERE o.experience_id = v.experience_id)"
    " ORDER BY 1"
)
"""Each experience's latest version whose note still has its words, and whether an older renderer
made it."""
_DUE: Final = f"{_UNRENDERED} UNION ALL {_REFRESH} ORDER BY 1"
_NOTE: Final = (
    "SELECT e.seq, e.subject_kind, e.subject_id, e.workspace_id, e.actor_kind, e.actor_id,"
    " e.occurred_us, e.attrs, x.text, CASE e.subject_kind"
    " WHEN 'trial' THEN (SELECT task_id FROM trial WHERE trial_id ="
    " e.subject_id) WHEN 'task' THEN e.subject_id END AS task_id, CASE e.subject_kind"
    " WHEN 'trial' THEN (SELECT goal_id FROM trial_scope WHERE trial_id = e.subject_id)"
    " WHEN 'task' THEN (SELECT goal_id FROM task_scope WHERE task_id = e.subject_id)"
    " ELSE e.subject_id END AS goal_id FROM event e JOIN event_text x ON x.seq = e.seq"
    " WHERE e.seq = ?"
)


def render_pending(log: HostLog, blobs: Path, *, refresh: bool = True) -> list[str]:
    """Render new notes in log order. Refresh older renderer output during background recovery.
    Each body is written before its event, and its existing identity survives a refresh."""
    query, args = (_DUE, (RENDERER_VERSION,)) if refresh else (_UNRENDERED + " ORDER BY e.seq", ())
    return _keep_versions(log, blobs, _render(log, log.read(query, args)))


def refresh_rendered(log: HostLog, blobs: Path) -> list[str]:
    """Refresh older versions after the Host starts serving, and make again each body the store
    lacks, as a restored workspace's: the same note gives the same bytes under the same version."""
    return _keep_versions(log, blobs, _refreshed(log, blobs))


def _refreshed(log: HostLog, blobs: Path) -> Iterator[_Rendered]:
    """Each new version due, rendered as it is asked for and let go with the next."""
    for *asked, body, older in log.read(_LATEST, (RENDERER_VERSION,)):
        if older:
            yield from _render(log, [asked])
        elif not (blobs / blake3_hex(body)).is_file():
            for made in _render(log, [asked]):
                if digest(made.body) == body:
                    keep_body(blobs, body, made.body)
                else:  # a fact it cites reads otherwise here: a version of its own
                    yield made


class _Rendered(NamedTuple):
    """A note, with its layer's scope, as it renders with what the log holds now."""

    note: dict[str, Any]
    body: bytes
    experience: str | None
    """The experience it is a version of; None for a note's first."""
    version: int
    """The version before it."""


def _render(log: HostLog, due: Iterable[Sequence[Any]]) -> Iterator[_Rendered]:
    """Each note due, by its place, with the experience and the version it has."""
    for note_seq, experience, version in due:
        note = dict(zip(_COLUMNS, log.read(_NOTE, (note_seq,))[0], strict=True))
        written = json.loads(note["text"])  # decoded once, for its citations and its body
        facts = {row[0]: tuple(row[1:]) for row in log.read(_FACTS, (json.dumps(cited(written)),))}
        yield _Rendered(note, render(note, written, facts), experience, version)


def _keep_versions(log: HostLog, blobs: Path, due: Iterable[_Rendered]) -> list[str]:
    rendered = []
    for note, body, experience, version in due:
        named = digest(body)
        keep_body(blobs, named, body)
        attrs = {
            "version": version + 1,
            "note_seq": note["seq"],
            "body": named,
            "size": len(body),
            "renderer_version": RENDERER_VERSION,
            "known_us": note["occurred_us"],
        }
        if note["task_id"] is not None:
            attrs["task_id"] = note["task_id"]
        rendered.append((experience, attrs, note["workspace_id"]))
    if not rendered:
        return []
    made = []
    with log.unit() as con:  # a note another renderer took meanwhile is not rendered twice
        taken = set(
            json.loads(
                con.execute(
                    "SELECT json_group_array(DISTINCT note_seq) FROM experience_version"
                    " WHERE note_seq IN (SELECT value FROM json_each(?))",
                    (json.dumps([attrs["note_seq"] for _, attrs, _ in rendered]),),
                ).fetchone()[0]
            )
        )
        events: list[LogSetEvent] = []
        for experience, attrs, workspace in rendered:
            if attrs["version"] == 1 and attrs["note_seq"] in taken:
                continue
            experience = experience or str(uuid7())
            events.append(("experience.recorded", ("experience", experience), attrs, workspace))
            made.append(experience)
        log.record_set(events)
    return made


_COLUMNS: Final = (
    "seq",
    "subject_kind",
    "subject_id",
    "workspace_id",
    "actor_kind",
    "actor_id",
    "occurred_us",
    "attrs",
    "text",
    "task_id",
    "goal_id",
)


def keep_body(blobs: Path, named: str, body: bytes) -> None:
    """Keep the verified body as blobs/<hex>, replacing any torn body under its name."""
    path = blobs / blake3_hex(named)
    try:
        existing_hash = verified_file_digest(path)
        if existing_hash == named:
            return
    except FileNotFoundError:
        pass
    make_body_directory(blobs)
    partial = path.with_name(f".{path.name}.{uuid4().hex}.partial")
    try:
        publish_body(partial, path, sealed=seal_bytes(partial, body))
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
