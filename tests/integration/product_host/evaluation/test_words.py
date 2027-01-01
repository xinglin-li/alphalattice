"""Which finished works wait for the person's word, and who may give one."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from alphalattice.control.product_host.composition import record_operations as record
from alphalattice.control.product_host.evaluation import words
from alphalattice.foundation.data_layer import work_words
from alphalattice.foundation.data_layer.history_entries import goal_spans
from alphalattice.interface.local_application.answers import ANSWERS
from tests._support.goal_stores import damaged
from tests._support.history_fixtures import recording_history as recording_history
from tests.integration.composition.test_record_operations import ENDED, Bench
from tests.integration.composition.test_record_operations import bench as bench
from tests.integration.composition.test_record_operations import worked as worked

TEST_SOURCE = "src/alphalattice/control/product_host/evaluation/words.py"
CALM = "Calm names"
STAYS = "The best of them is too dear to hold."


def _judge(bench: Bench, name: str, word: str, caller: str = "HUMAN", **given: Any) -> Any:
    """The answer to a word on the work of this name, held to its declared shape."""
    asked = {"record_said": None, "record_replaces": None} | given
    request: Any = SimpleNamespace(
        operation="RECORD_JUDGE", record_id=bench.keys[name], record_word=word, **asked
    )
    call: Any = SimpleNamespace(request=request, operations=bench.host, caller=caller)
    answer = words.judged(call)
    if answer["status"] != "REFUSED":
        ANSWERS["RECORD_JUDGE"].model_validate(answer)
    return answer


def _standing(bench: Bench) -> tuple[work_words.Judged, ...]:
    return work_words.standing(bench.log, bench.workspace)


def _page(bench: Bench, days: int = 1) -> dict[str, list[str]]:
    """The names of the works of the page's two lists, this many days after they ended."""
    _, ended_us = goal_spans(bench.log, bench.workspace)[bench.keys[CALM]]
    assert ended_us is not None
    ended = datetime.fromtimestamp(ended_us / 1e6, UTC)
    bench.host.goals.clock = lambda: ended + timedelta(days=days)
    called = {key: name for name, key in bench.keys.items()}
    answer: Any = words.read_workbench_words(bench.host, {})
    assert answer["counts"] == {name: len(answer[name]) for name in ("waiting", "judged")}
    return {name: [called[row["id"]] for row in answer[name]] for name in ("waiting", "judged")}


@pytest.mark.proves("product_host.a_finished_work_waits_for_the_persons_word")
def test_only_a_study_that_came_to_a_result_waits_and_for_thirty_days(worked: Bench) -> None:
    """No daily update, first use, file scored by itself, work given up, stopped or unreadable
    waits; the one that does leaves by a word, or by its age."""
    assert _page(worked, 30) == {"waiting": [CALM], "judged": []}
    assert _page(worked, 31) == {"waiting": [], "judged": []}
    _judge(worked, CALM, "adopted")
    assert _page(worked, 31) == {"waiting": [], "judged": [CALM]}


@pytest.mark.proves("product_host.a_finished_work_waits_for_the_persons_word")
@pytest.mark.parametrize("name", ["First use", "loose", "day", "Dropped", "Stuck"])
def test_a_word_on_what_came_to_no_result_is_refused(worked: Bench, name: str) -> None:
    """A work that never waits takes no word by its id either."""
    assert _judge(worked, name, "adopted")["failure_code"] == "record.word_on_no_result"


@pytest.mark.proves("product_host.a_finished_work_waits_for_the_persons_word")
def test_an_agent_gives_no_word_of_its_own(worked: Bench) -> None:
    """The refusal says whose it is, and the work goes on waiting."""
    refused = _judge(worked, CALM, "adopted", caller="EXTERNAL_AUTOMATION")
    assert refused["failure_code"] == "record.word_human_only"
    assert _page(worked)["waiting"] == [CALM]


@pytest.mark.proves("product_host.a_finished_work_waits_for_the_persons_word")
def test_a_word_stands_on_the_revision_its_work_closed_with(worked: Bench) -> None:
    """`record show` gives it whole; the work's own report leaves it with the person."""
    held = _judge(worked, CALM, "dropped", record_said=STAYS)["judged"]
    head = worked.host.goals.store.head(UUID(worked.keys[CALM]))
    (revision,) = worked.log.read(
        "SELECT json_extract(attrs, '$.revision') FROM event WHERE event_id = ?", (held["id"],)
    )
    assert revision[0] == head.goal_hash
    shown: Any = record.show(worked.host, worked.keys[CALM])
    assert shown["judged"] == held and held["said"] == STAYS
    exported: Any = record.show(worked.host, worked.keys[CALM], export=True)
    assert "judged" not in exported and STAYS not in exported["html"]


@pytest.mark.proves("product_host.a_finished_work_waits_for_the_persons_word")
def test_a_word_over_one_its_page_did_not_show_is_refused_with_the_one_that_stands(
    worked: Bench,
) -> None:
    """Named, the one that stands is replaced."""
    first = _judge(worked, CALM, "adopted")["judged"]
    refused = _judge(worked, CALM, "dropped")
    assert (refused["failure_code"], refused["judged"]) == ("record.word_moved", first)
    replaced = _judge(worked, CALM, "dropped", record_replaces=first["id"])["judged"]
    assert (replaced["word"], replaced["stage"]) == ("dropped", "untold")


@pytest.mark.proves("product_host.a_finished_work_waits_for_the_persons_word")
def test_a_word_to_redo_is_settled_by_the_work_opened_as_its_successor(worked: Bench) -> None:
    """The new work names the old one as its parent, and the old one's word says which it is."""
    _judge(worked, CALM, "redo", record_said=STAYS)
    declared = {
        "title": "Calm names again",
        "objective": "Without the dearest?",
        "kind": "RESEARCH",
        "parent_goal_id": worked.keys[CALM],
        "criteria": [{"criterion_id": "answer", "text": "Answer it."}],
    }
    again = worked.goal("Calm names again", declared=declared, **ENDED)
    shown: Any = record.show(worked.host, worked.keys[CALM])
    assert (shown["judged"]["stage"], shown["judged"]["redone_by"]) == ("settled", again)


@pytest.mark.proves("product_host.a_finished_work_waits_for_the_persons_word")
def test_a_work_taken_up_again_while_it_waits_goes_on_waiting(worked: Bench) -> None:
    """The work that names it as its parent is no word on it, and answers none given later."""
    declared = {
        "title": "Calm names again",
        "objective": "Without the dearest?",
        "kind": "RESEARCH",
        "parent_goal_id": worked.keys[CALM],
        "criteria": [{"criterion_id": "answer", "text": "Answer it."}],
    }
    worked.goal("Calm names again", declared=declared)
    assert _page(worked)["waiting"] == [CALM]
    assert _judge(worked, CALM, "redo")["judged"]["stage"] == "untold"


@pytest.mark.proves("product_host.a_finished_work_waits_for_the_persons_word")
def test_a_work_whose_record_is_damaged_takes_no_word_and_says_why(worked: Bench) -> None:
    """The page still reads, and the work goes on waiting in it."""
    damaged(worked.keys[CALM], "{}")
    refused = _judge(worked, CALM, "adopted")
    assert refused["status"] == "REFUSED"
    assert refused["failure_code"] == f"goal.text_damaged:{worked.keys[CALM]}"
    assert _page(worked)["waiting"] == [CALM]


@pytest.mark.proves("product_host.a_finished_work_waits_for_the_persons_word")
def test_a_sentence_that_holds_a_credential_is_refused(worked: Bench) -> None:
    """Nothing of it is recorded."""
    refused = _judge(worked, CALM, "adopted", record_said="Use sk-" + "a" * 24)
    assert refused["status"] == "REFUSED"
    assert _page(worked)["waiting"] == [CALM]


@pytest.mark.proves("product_host.a_finished_work_waits_for_the_persons_word")
def test_a_session_is_told_the_persons_words_once_and_a_later_word_anew(worked: Bench) -> None:
    """What it is told names the work, the word and the sentence, and is recorded as told once the
    answer is sent; the same work's next word is told as well."""
    untold = work_words.Untold()
    _judge(worked, CALM, "redo", record_said=STAYS)
    given = untold.take(_standing(worked))
    fields, told = words.told_to(worked.host, given, "claude", "s-1")
    review: Any = fields["person_review"]
    ((one,), said) = review["works"], record.show(worked.host, worked.keys[CALM])
    assert (one["id"], one["title"], one["word"], one["said"]) == (
        worked.keys[CALM],
        CALM,
        "redo",
        STAYS,
    )
    assert said["judged"]["stage"] == "untold" and "parent_goal_id" in review["words"]
    after_a_stop = work_words.Untold().take(_standing(worked))
    assert after_a_stop == given, "a Host that stopped before it was recorded tells it again"
    told()
    shown: Any = record.show(worked.host, worked.keys[CALM])
    assert shown["judged"]["stage"] == "told"
    assert work_words.Untold().take(_standing(worked)) == ()
    _judge(worked, CALM, "adopted", record_replaces=shown["judged"]["id"])
    (later,) = untold.take(_standing(worked))
    assert later.word == "adopted"
