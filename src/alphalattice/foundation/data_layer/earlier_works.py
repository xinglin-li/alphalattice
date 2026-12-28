"""The earlier works nearest a question, for the opening of a new one: which they are, by their
reviews' words and meaning, what each came to and taught, as its lessons stand now, and which of
them the person dropped.

No question waits for a model: where the search by meaning is not installed, not readable or not
open yet, the reviews' words alone answer, and the answer names the missing half.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final, NamedTuple

import alphalattice.foundation.data_layer.lessons as lessons
from alphalattice.foundation.data_layer import recall, work_words
from alphalattice.foundation.data_layer.experiences import _READ_REVIEW
from alphalattice.foundation.data_layer.history_runtime import _held_log
from alphalattice.kernel.execution import execution_port

ALIKE: Final = 0.15
"""The least likeness in meaning (a cosine of the retrieval store's encoder) of a work worth
handing over, by what its review says (`recall.likeness`). Measured over twelve made reviews, short
and long: the same question in other words was 0.19 or more, asked in Chinese 0.07 to 0.42, and
questions on nothing in them at most 0.16, one in a hundred above the line. So it keeps the unlike
out and can miss a work asked about in another language."""
MOST: Final = 3
"""The most earlier works an opening is handed."""
_QUESTION: Final = 512
"""The characters of a question the search reads."""
_WORK: Final = (
    f"WITH review AS ({_READ_REVIEW}) SELECT v.note_seq, r.text, r.verdict FROM review r"
    " JOIN experience_version v ON v.experience_id = r.experience_id AND v.version = r.version"
    " WHERE r.replaced_us IS NULL AND r.workspace_id = ?1 AND coalesce(r.goal_id, r.subject_id)"
    " = ?2 ORDER BY r.subject_kind = 'goal' DESC, v.note_seq DESC, v.version DESC LIMIT 1"
)
"""A work's own review where it has one, else the newest of a try or Task of it."""
_WORKS: Final = (
    f"WITH review AS ({_READ_REVIEW}) SELECT coalesce(r.goal_id, r.subject_id)"
    " FROM json_each(?) j JOIN review r ON r.experience_id = j.value GROUP BY 1 ORDER BY min(j.key)"
)
"""The goal each experience's review is of or belongs to, else what was reviewed; each once, in the
order the experiences are named."""
FEW: Final = 8
"""The reviews brought in on the way of a question or of a goal's end, about 0.02 s each."""
_LESSONS: Final = 500
"""The most lessons an opening's own are chosen from, as a brief's are."""
_UNREVIEWED: Final = (
    f"WITH review AS ({_READ_REVIEW}) SELECT count(*) FROM goal g WHERE g.workspace_id = ?"
    " AND g.closed_seq IS NOT NULL AND g.goal_id NOT IN"
    " (SELECT goal_id FROM review WHERE goal_id IS NOT NULL)"
)
_VERDICTS: Final = ("failure", "inconclusive", "success")
"""The order an opening shows its works in, after those the person dropped: what failed is the first
to know."""


class EarlierWork(NamedTuple):
    """What an earlier work asked and came to, as its review says it."""

    work: str
    question: str
    conclusion: str
    verdict: str
    note: int
    """Its review's place in the log."""
    said: tuple[str | dict[str, Any], ...] = ()
    """The review's own list of lessons."""
    dropped: work_words.Judged | None = None
    """The person's word that stands on it, where they dropped it."""


class Nearest(NamedTuple):
    """The earlier works a question was handed, those the person dropped first and then those that
    failed; why the search by meaning
    did not answer, None when it did; how many ended goals no search finds, for they have no
    review; whether the next search needs `make_ready` first; and how many of the works its reader
    had no room for."""

    works: tuple[EarlierWork, ...] = ()
    missing: recall.ClosedHalf | None = None
    unreviewed: int = 0
    unready: bool = False
    left: int = 0


def nearest(question: str) -> Nearest:
    """At most `MOST` earlier works of the Host's workspace by the memory score of their reviews
    against `question`; none while the history is not open. By words and meaning, of what is alike
    at all and of that what the person dropped first, where the models are open and at most `FEW`
    reviews have to be brought in first; else by the words alone, as their index stands, where one
    common word finds a work and so moves none before a nearer one."""
    with _held_log() as held:
        if held is None or held[1] is None:
            return Nearest()
        log, workspace, root = held
    missing = recall.missing_half(log)
    behind = recall.behind(log, embedded=missing is None)
    if missing is None and behind > FEW:
        missing = "NOT_IN_TIME"
    asked = question[:_QUESTION]
    hits, _ = recall.recall(
        log,
        Path(root),
        query=asked,
        workspace=workspace,
        cutoff_us=log.clock(),
        limit=recall.CANDIDATES,
        words_alone=missing is not None,
    )
    if missing is None:
        alike = recall.likeness(log, asked, [one.hit.text for one in hits])
        if alike is None:
            missing = "NOT_INSTALLED"  # their folder went since: the words found these
        else:
            hits = tuple(one for one, near in zip(hits, alike, strict=True) if near >= ALIKE)
    named = json.dumps(list(dict.fromkeys(one.hit.hit.source_id for one in hits)))
    works = [str(row[0]) for row in log.read(_WORKS, (named,))]
    if missing is None:
        words = work_words.standing(log, workspace, works)
        dropped = {one.work for one in words if one.word == "dropped"}
        works.sort(key=lambda work: work not in dropped)
    unready = missing == "NOT_IN_TIME" or (missing is not None and behind > 0)
    return Nearest(read(works[:MOST]), missing, unreviewed(), unready)


def again(works: Sequence[str]) -> Nearest:
    """The works a question was handed before, as they stand now; nothing is searched."""
    return Nearest(read(works), None, unreviewed())


def bring_in() -> None:
    """Bring the reviews just recorded into the search by words, where at most `FEW` wait for it;
    more are `make_ready`'s."""
    with _held_log() as held:
        if held is None:
            return
        log, _, root = held
    if recall.behind(log, embedded=False) <= FEW:
        recall.bring_in(log, Path(root))


def make_ready() -> None:
    """Bring every review in and open the models, off the caller's path and one at a time."""
    execution_port().process_threads("experience-render", workers=1).submit_latest(
        "recall", _make_ready
    )


def _make_ready() -> None:
    with _held_log() as held:
        if held is None:
            return
        log, _, root = held
    recall.make_ready(log, Path(root))


def lessons_near(goal: str) -> list[tuple[str, str]]:
    """The lessons an opening of `goal` shows (`lessons.for_opening`), each with its state."""
    with _held_log() as held:
        if held is None:
            return []
        shown, _, _ = lessons.for_opening(held[0], goal, cutoff_us=None, limit=_LESSONS)
    return [(one["text"], one["state"]) for one in shown]


def taught(work: EarlierWork) -> tuple[tuple[str, str], ...]:
    """Each lesson of an earlier work with its state now, those borne out first; a broken one is
    left out."""
    with _held_log() as held:
        return () if held is None else lessons.taught(held[0], work.note, work.said)


def read(works: Sequence[str]) -> tuple[EarlierWork, ...]:
    """What each of `works` came to, those the person dropped first and then those that failed; one
    whose review is gone is left out."""
    with _held_log() as held:
        if held is None or held[1] is None:
            return ()
        log, workspace, _ = held
        words = {one.work: one for one in work_words.standing(log, workspace, works)}
        found = []
        for work in works:
            word = words.get(work)
            dropped = None if word is None or word.word != "dropped" else word
            for seq, text, verdict in log.read(_WORK, (workspace, work)):
                said = json.loads(text)
                came = said["hypothesis"], said["conclusion"], verdict
                found.append(EarlierWork(work, *came, int(seq), tuple(said["lessons"]), dropped))
        found.sort(key=lambda one: (one.dropped is None, _VERDICTS.index(one.verdict)))
        return tuple(found)


def unreviewed() -> int:
    """How many goals of the Host's workspace ended with no review, which no search finds."""
    with _held_log() as held:
        if held is None:
            return 0
        ((count,),) = held[0].read(_UNREVIEWED, (held[1],))
        return int(count)


__all__ = [
    "MOST",
    "EarlierWork",
    "Nearest",
    "again",
    "bring_in",
    "lessons_near",
    "make_ready",
    "nearest",
    "read",
    "taught",
    "unreviewed",
]
