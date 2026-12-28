"""The person's word on a finished work, as the log keeps it and hands it on."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest

from alphalattice.foundation.data_layer import history, work_words
from alphalattice.foundation.data_layer.log import HostLog
from tests._support.history_fixtures import recording_history as recording_history

TEST_SOURCE = "src/alphalattice/foundation/data_layer/work_words.py"
PERSON = ("person", "HUMAN")


def _log() -> HostLog:
    held = history.opened_log()
    assert held is not None
    return held[0]


def _judge(work: str, word: Any, said: str | None = None, **given: Any) -> work_words.Judged:
    given = {"revision": "rev-1", "saw": None, "actor": PERSON} | given
    return work_words.judge(_log(), work, word, said, **given)


@pytest.mark.proves("data_layer.the_persons_word_stands_on_a_finished_work")
def test_a_later_word_replaces_an_earlier_one_and_both_stay(recording_history: str) -> None:
    """The word that stands is the last; the log still holds the first, which the last one names."""
    work = str(uuid4())
    first = _judge(work, "adopted", workspace=recording_history)
    last = _judge(work, "dropped", "太贵了", saw=first.id, workspace=recording_history)
    assert work_words.standing(_log(), recording_history) == (last,)
    assert (last.word, last.said, last.revision, last.stage) == (
        "dropped",
        "太贵了",
        "rev-1",
        "untold",
    )
    kept = _log().read(
        "SELECT event_id, json_extract(attrs, '$.replaces') AS replaces, actor_kind FROM event"
        " WHERE type = 'work.judged' AND subject_id = ? ORDER BY seq",
        (work,),
    )
    assert [tuple(row) for row in kept] == [
        (first.id, None, "person"),
        (last.id, first.id, "person"),
    ]


@pytest.mark.proves("data_layer.the_persons_word_stands_on_a_finished_work")
def test_a_word_is_its_workspaces_alone(recording_history: str) -> None:
    """The same work in two workspaces has a word in each, and neither shows the other's nor is
    settled by a work opened there."""
    work, other = str(uuid4()), f"other-{uuid4().hex[:8]}"
    _log().record("workspace.created", ("workspace", other), {"name": other}, workspace=other)
    here = _judge(work, "redo", workspace=recording_history)
    there = _judge(work, "redo", workspace=other)
    said = {"title": "Again", "parent": work}
    _log().record("goal.set", ("goal", again := str(uuid4())), said, workspace=other)
    assert work_words.standing(_log(), recording_history, [work]) == (here,)
    assert work_words.standing(_log(), other, [work]) == (there._replace(redone_by=again),)
