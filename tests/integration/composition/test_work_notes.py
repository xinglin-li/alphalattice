"""The Host's one writer of what no record can say later."""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from alphalattice.control.product_host.composition import record_operations, work_notes
from alphalattice.control.product_host.composition.work_notes import DayWord, WorkNotes
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.history_forward_record import record_book, record_review
from alphalattice.foundation.data_layer.history_work_facts import unconcluded
from alphalattice.foundation.data_layer.log import uuid7
from alphalattice.interface.local_application.cli_contract import REQUEST_LANGUAGE
from alphalattice.kernel.execution import Timers
from tests._support.history_fixtures import recording_history as recording_history

TEST_SOURCE = "src/alphalattice/control/product_host/composition/work_notes.py"

NOW = datetime(2026, 12, 24, 15, tzinfo=UTC)
PASSED = {"word": "passed", "slots": {}, "tone": "good"}
DECLINED = {"word": "declined", "slots": {}, "tone": "bad"}
UPDATE = "00000000-0000-0000-0000-000000000003"


class Host:
    """A Host that is idle until told, whose reviews say what `days` says."""

    def __init__(self) -> None:
        self.days: dict[str, Any] = {}
        self.asked: list[str] = []
        self.idle = True
        self.dispatcher: Any = SimpleNamespace(
            clock=lambda: NOW, foreground_idle=lambda: self.idle, watch_foreground_idle=self.watch
        )

    def watch(self, wake: Callable[[], None]) -> None:
        """A Host that starts idle offers that moment at once."""
        self.woken = wake
        wake()

    def day_word(self, review: str) -> DayWord | None:
        """What the review came to; a lost one is refused."""
        self.asked.append(review)
        said = self.days[review]
        if isinstance(said, Exception):
            raise said
        return said


@pytest.fixture
def host(recording_history: str) -> Host:
    """The Host of an empty workspace whose history records."""
    return Host()


def events(kind: str) -> list[tuple[str, str | None]]:
    """The subject of each event of this kind, and the review it is of."""
    opened = history.opened_log()
    assert opened is not None
    found = opened[0].read(
        "SELECT subject_id, json_extract(attrs, '$.review') FROM event WHERE type = ? ORDER BY seq",
        (kind,),
    )
    return [(row[0], row[1]) for row in found]


def reviewed(*names: str) -> None:
    """A book and its published review of each name."""
    opened = history.opened_log()
    assert opened is not None
    for name in names:
        named = {"publication": f"book {name}", "proposal": "p", "chain": "c"}
        moments = {"entry_open_us": 1, "holding_end_open_us": 2}
        record_book(*opened, **named, formation_session=NOW.date(), **moments)
        record_review(*opened, publication=named["publication"], review=name)


@pytest.mark.proves("composition.a_days_word_and_a_first_opening_are_kept")
def test_a_day_comes_to_its_word_once_its_committee_closed(host: Host) -> None:
    """The word is written once, each review's in the order they were published; one that cannot
    be read is not asked again."""
    reviewed("open", "lost", "plain")
    closes = NOW + timedelta(minutes=20)
    host.days = {"open": DayWord("t1", None, closes), "plain": DayWord("t2", PASSED)}
    host.days["lost"] = ValueError("research_history.entry_unreadable")
    notes = WorkNotes(host, Timers())

    notes.write()

    assert events("day.concluded") == [("t2", "plain")]
    assert notes._wake.seconds_until_due(NOW) == 20 * 60
    host.days["open"] = DayWord("t1", DECLINED)
    notes.write()
    notes.write()
    assert events("day.concluded") == [("t2", "plain"), ("t1", "open")]
    assert host.asked == ["open", "lost", "plain", "open"]


@pytest.mark.proves("composition.a_days_word_and_a_first_opening_are_kept")
def test_a_first_opening_is_kept_and_no_page_waits_for_it(host: Host) -> None:
    """An entry, a day and a review each once, under the entry the day belongs to; while another
    writer holds the log it is dropped, and the next opening is kept."""
    opened = history.opened_log()
    assert opened is not None
    log, _workspace = opened
    notes = WorkNotes(host, Timers())
    work = uuid7()
    pages: list[dict[str, object]] = [
        {"status": "RECORD_ENTRY", "id": work},
        {"status": "TODAY", "selector": {"update_task_id": UPDATE}},
        {"status": "REVIEW", "selector": {"update_task_id": UPDATE}},
        {"status": "RECORD", "entries": []},
        {"status": "NOT_REVIEWED", "selector": None},
    ]
    held, done = threading.Event(), threading.Event()

    def other() -> None:
        with log.unit():
            held.set()
            done.wait(30)

    writer = threading.Thread(target=other)
    writer.start()
    assert held.wait(30)
    try:
        assert notes.shown(pages[0]) is pages[0]
        notes._note_openings(*opened)
    finally:
        done.set()
        writer.join()
    assert events("workbench.opened") == []
    for page in pages * 2:
        notes.shown(page)
        notes.write()

    assert events("workbench.opened") == [(work, None), (UPDATE, None)]


@pytest.mark.proves("composition.a_days_word_and_a_first_opening_are_kept")
def test_the_writer_lets_the_hosts_own_work_go_first(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    """While the Host has work no review is read, nor in an idle moment before it showed a page;
    the next one after a page reads them, on the writer's own thread."""
    opened = history.opened_log()
    assert opened is not None
    reviewed("one", "two")
    host.days = {"one": DayWord("t1", PASSED), "two": DayWord("t2", PASSED)}
    notes, written = WorkNotes(host, Timers()), threading.Event()
    host.idle = False
    WorkNotes(host, Timers()).write()
    assert host.asked == [] and len(unconcluded(*opened)) == 2

    asked, host.idle = host.day_word, True

    def last(review: str) -> DayWord | None:
        if review == "two":
            written.set()
        return asked(review)

    monkeypatch.setattr(host, "day_word", last)
    notes.start()
    others = set(threading.enumerate())  # another Host's writer of this process may still be ending
    host.woken()
    assert "work-notes" not in {one.name for one in set(threading.enumerate()) - others}
    notes.shown({"status": "RECORD", "entries": []})
    host.woken()

    assert written.wait(30) and notes.close(30)
    assert unconcluded(*opened) == ()


@pytest.mark.proves("composition.a_worker_never_started_closes_quietly")
def test_a_writer_its_host_failed_before_starting_closes_quietly(host: Host) -> None:
    """A Host that fails before it starts its workers closes them all the same: nothing is waited
    for, and nothing is raised over the failure that stopped it."""
    assert WorkNotes(host, Timers()).close(0.0)


@pytest.mark.proves("composition.a_finished_works_end_waits_for_no_send")
def test_a_finished_work_is_sent_on_once_and_one_that_did_not_arrive_at_the_next_start(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One at a time while the Host is idle, in the language its end was asked in. What arrived or
    is too large is done with; after one that did not arrive the rest wait for the next start, and
    so does one whose record could not be read, which holds up no other."""
    works = [str(UUID(int=n)) for n in range(1, 6)]
    for work in works:
        history.record("goal.set", ("goal", work), {"title": work})
        history.record("goal.closed", ("goal", work), {"state": "done", "tell": "zh"})
    sent: list[tuple[str, str]] = []
    came: list[Callable[[str | None], None]] = []
    unread, tried = {works[0]}, []

    def steps_of(_host: Host, work: str) -> Any:
        """One step, named in the language of whoever ended the work."""
        tried.append(work)
        named = SimpleNamespace(name=REQUEST_LANGUAGE.get())
        return None if work in unread else SimpleNamespace(work=work, steps=lambda: [named])

    def finished_work(work: str, steps: Any, told: Callable[[str | None], None]) -> None:
        sent.append((work, steps[0].name))
        came.append(told)

    receiver = SimpleNamespace(finished_work=finished_work)
    monkeypatch.setattr(work_notes, "remote_spans", lambda: receiver)
    monkeypatch.setattr(record_operations, "steps_of", steps_of)
    notes, host.idle = WorkNotes(host, Timers()), False
    notes.write()
    assert sent == []
    host.idle = True
    for said in ("sent", "too_large", None):
        notes.write()
        notes.write()  # one is on its way: no other leaves beside it
        came[-1](said)
    notes.write()
    assert sent == [(work, "zh") for work in works[1:4]]
    assert events("work.sent_on") == [(work, None) for work in works[1:3]]
    assert tried == works[:4]  # the unread one was asked for once
    assert notes.close(30)  # an answer that arrived woke this Host's own writer: it ends first

    unread.clear()
    after = WorkNotes(host, Timers())
    after.write()
    assert after.close(0.0)  # the Host stops while its answer is on the way
    came[-1]("sent")
    WorkNotes(host, Timers()).write()
    assert [work for work, _ in sent[3:]] == [works[0], works[3]]
    history.close_history()
    came[-1]("sent")  # one that answers once the log has closed troubles nobody
