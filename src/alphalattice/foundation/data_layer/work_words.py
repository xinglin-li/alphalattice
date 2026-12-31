"""The person's word on a finished work: adopted, to be redone or dropped, with a sentence if they
gave one.

A word is one `work.judged` event of the workspace. Its subject is the work, it names the revision
it was said of and the word it replaces, and its text is the person's sentence. A later word on the
same work replaces an earlier one, and both stay. `work.word_told` says that an app's session was
told of it. A word to redo is answered by a work opened after it that names this one as its parent.

A word grants nothing: it moves no verdict, no count and no threshold, puts nothing to work, and
nothing that judges reads one.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Collection, Iterable, Sequence
from typing import TYPE_CHECKING, Final, Literal, NamedTuple, cast, get_args

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer.history_runtime import opened_log
from alphalattice.foundation.data_layer.log import HostLog, define_in
from alphalattice.foundation.data_layer.project import GOAL_WORDS

if TYPE_CHECKING:
    import sqlite3

type Word = Literal["adopted", "redo", "dropped"]
WORDS: Final[tuple[Word, ...]] = get_args(Word.__value__)
JUDGED: Final = "work.judged"
TOLD: Final = "work.word_told"
_DEFINITIONS: Final = {
    JUDGED: (
        "The person adopted a finished work, asked for it again or dropped it; its text is what"
        " they added.",
        {"required": ["revision", "word"], "text": "optional", "durable": True},
    ),
    TOLD: (
        "An app's session was told of the person's word on a work.",
        {"required": ["word", "host", "session"], "text": "none", "durable": True},
    ),
}
MOVED: Final = "record.word_moved"
"""The refusal of a word said while another one stood that its page did not show."""
_STANDING: Final = (
    "SELECT j.event_id, j.subject_id, json_extract(j.attrs, '$.revision'),"
    " json_extract(j.attrs, '$.word'), x.text, j.occurred_us,"
    f" (SELECT min(t.occurred_us) FROM event t WHERE t.type = '{TOLD}'"
    " AND t.subject_id = j.subject_id AND json_extract(t.attrs, '$.word') = j.event_id),"
    f" (SELECT g.subject_id FROM event g WHERE g.type IN {GOAL_WORDS} AND g.seq > j.seq"
    " AND +g.workspace_id = j.workspace_id"
    " AND json_extract(g.attrs, '$.parent') = j.subject_id ORDER BY g.seq LIMIT 1)"
    " FROM event j LEFT JOIN event_text x ON x.seq = j.seq"
    f" WHERE j.type = '{JUDGED}' AND +j.workspace_id = ?1 AND NOT EXISTS (SELECT 1 FROM event n"
    f" WHERE n.type = '{JUDGED}' AND n.subject_id = j.subject_id"
    " AND n.workspace_id = j.workspace_id AND n.seq > j.seq)"
    " AND (?2 IS NULL OR j.subject_id IN (SELECT value FROM json_each(?2)))"
    " ORDER BY j.seq DESC"
)
"""Each work's latest word in a workspace, the newest first."""


class Judged(NamedTuple):
    """The word that stands on a work."""

    id: str
    work: str
    revision: str
    word: Word
    said: str | None
    """What they added, as they wrote it; None where they added nothing."""
    said_us: int
    told_us: int | None
    """When an app's session was first told of it."""
    redone_by: str | None
    """The first work opened after it in its workspace that names this one as its parent."""

    @property
    def stage(self) -> Literal["untold", "told", "settled"]:
        """How far it came: a word to redo is settled by the work that takes it up, any other as
        soon as it is told."""
        if self.redone_by if self.word == "redo" else self.told_us:
            return "settled"
        return "untold" if self.told_us is None else "told"


def standing(
    log: HostLog, workspace: str, works: Collection[str] | None = None
) -> tuple[Judged, ...]:
    """The words that stand in a workspace, or on these works of it, the newest first."""
    named = None if works is None else json.dumps(sorted(works))
    return tuple(Judged(*row) for row in log.read(_STANDING, (workspace, named)))


def judge(
    log: HostLog,
    work: str,
    word: Word,
    said: str | None,
    *,
    revision: str,
    saw: str | None,
    workspace: str,
    actor: tuple[str, str],
) -> Judged:
    """Record the person's word on this revision of a work.

    Args:
        log: The Host's log.
        work: The goal's id.
        word: One of `WORDS`.
        said: What they added.
        revision: The goal's hash the word is about.
        saw: The word that stood where they gave this one, by its id; None where none did.
        workspace: The Host's.
        actor: Who sent it.

    Raises:
        DataError: `record.word_moved` where another word stands than the one they saw.
    """
    with log.unit() as con:
        before = next(iter(standing(log, workspace, [work])), None)
        if (None if before is None else before.id) != saw:
            raise DataError(f"another word stands on {work}", code=MOVED)
        attrs = {"revision": revision, "word": word} | ({} if saw is None else {"replaces": saw})
        _record(log, con, JUDGED, work, attrs, said, workspace=workspace, actor=actor)
        (held,) = standing(log, workspace, [work])
    return held


class Untold:
    """The words no app's session was told of yet, given out a few at a time.

    Those given out are held for `HELD` seconds, so that two sessions that ask at once are not told
    the same. A word is told once `tell` records it; one whose answer never arrived is free again
    after that time, since a word told twice is right and one lost is not."""

    MOST: Final = 3
    HELD: Final = 60.0

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        """Hold none; `clock` gives the seconds a held word waits by."""
        self._clock, self._lock = clock, threading.Lock()
        self._held: dict[str, float] = {}

    def due(self) -> tuple[Judged, ...]:
        """`take` from the words that stand in the Host's workspace; none while no log is open."""
        opened = opened_log()
        return () if opened is None else self.take(standing(*opened))

    def take(self, words: Sequence[Judged]) -> tuple[Judged, ...]:
        """The first of these words, the newest first as `standing` gives them, that were told to
        nobody and are not on their way."""
        with self._lock:
            now = self._clock()
            self._held = {word: until for word, until in self._held.items() if until > now}
            free = [one for one in words if one.told_us is None and one.id not in self._held]
            free = free[: self.MOST]
            self._held |= {one.id: now + self.HELD for one in free}
        return tuple(free)


def tell(log: HostLog, words: Iterable[Judged], *, workspace: str, host: str, session: str) -> None:
    """Record that this session was told of these words."""
    with log.unit() as con:
        for one in words:
            attrs = {"word": one.id, "host": host, "session": session}
            _record(
                log, con, TOLD, one.work, attrs, None, workspace=workspace, actor=("host", "host")
            )


def _record(
    log: HostLog,
    con: sqlite3.Connection,
    kind: str,
    work: str,
    attrs: dict[str, str],
    text: str | None,
    *,
    workspace: str,
    actor: tuple[str, str],
) -> None:
    words, form = _DEFINITIONS[kind]
    spec = {"work": False, "subject": "goal"} | cast("dict[str, object]", form)
    define_in(log, con, "event_type", kind, words, spec, workspace=workspace)
    log.record(kind, ("goal", work), attrs, text=text, workspace=workspace, actor=actor)


__all__ = [
    "JUDGED",
    "MOVED",
    "TOLD",
    "WORDS",
    "Judged",
    "Untold",
    "Word",
    "judge",
    "standing",
    "tell",
]
