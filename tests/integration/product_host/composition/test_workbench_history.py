"""What History says of each request, and which records it opens to say so."""

import os
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID

import pytest

from alphalattice.control.product_host.composition import committee, workbench_history
from alphalattice.control.product_host.composition.research_history import ResearchHistory
from alphalattice.control.product_host.composition.workbench_history import (
    SHOWN,
    read_workbench_history,
)
from alphalattice.control.product_host.publication.goals import GoalStore
from alphalattice.interface.local_application.goals import GoalTaskFact
from alphalattice.interface.local_application.web import LocalWebError

TEST_SOURCE = "src/alphalattice/control/product_host/composition/workbench_history.py"
START = datetime(2026, 12, 14, 14, tzinfo=UTC)
UPDATE = "portfolio_public_watermark_advancement"
READING = "alternative_evidence.document_intelligence"
BOOK = str(UUID(int=700))


def _at(minutes, day=0):
    return START + timedelta(days=day, minutes=minutes)


def _goal_id(day):
    """An id that names its time, as every new request's does; an older one names none."""
    return UUID(int=(day << 80) | (7 << 76) | (2 << 62) | day)


def _old_id(day):
    return UUID(int=(5 << 76) | (2 << 62) | day)


def _task(number, kind, at, state="SUCCEEDED"):
    return GoalTaskFact(task_id=UUID(int=number), kind=kind, state=state, updated_at=at)


def _reference(operation, **request):
    return SimpleNamespace(request={"operation": operation, **request})


def _goal(day, *, kind="RESEARCH", ended=20, state="COMPLETE", reviewed=True, tasks=None):
    """One request of a day: an update after 8 minutes, filings read after 12, done after 20."""
    if tasks is None:
        tasks = (_task(day, UPDATE, _at(8, day)), _task(900 + day, READING, _at(12, day)))
    review = _reference(
        "EVIDENCE_CRO_EXPORT",
        update_task_id=str(UUID(int=day)),
        review_publication_hash=f"review {day}",
    )
    done = SimpleNamespace(
        tasks=tasks,
        checked_at=_at(ended, day),
    )
    return SimpleNamespace(
        goal_id=_goal_id(day),
        declaration=SimpleNamespace(
            kind=kind, title=f"Asked on day {day}", target_date=None, opener=None
        ),
        completion=done if state == "COMPLETE" else None,
        submission=SimpleNamespace(outcome="ACHIEVED") if state == "COMPLETE" else None,
        state=state,
        intent_registered_at=_at(0, day),
        recorded_at=_at(ended, day),
        references=[review] if reviewed else [],
    )


class _nothing_held:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None


def _host(goals, *, reads=None, ledger=(), broken=(), heads=None, latest=None):
    """A Host over these goals, by id. It counts each record it opens in `reads`; `heads` holds a
    file for each goal, chosen from by the goal store's own rule; `latest` is why an update's own
    last publication cannot be read."""
    reads = [] if reads is None else reads

    def head(goal_id):
        reads.append(("goal", goal_id))
        found = goals.get(goal_id)
        if isinstance(found, Exception):
            raise found
        return found

    def review(name):
        reads.append(("review", name))
        if name in broken:
            raise ValueError("cro_review.publication_tampered")
        day = int(name.split()[-1])
        subject = SimpleNamespace(
            update_task_id=UUID(int=day),
            update_publication_hash=f"book {day}",
            entry_session=_at(0, day).date().isoformat(),
            checkpoint_hash=f"checkpoint {day}",
        )
        dossier = SimpleNamespace(
            update_subject=subject,
            held_count=100 + day,
            model_dump=lambda mode, include: {"coverage": {"unavailable_reasons": []}},
        )
        return SimpleNamespace(
            dossier=dossier,
            recommendation=SimpleNamespace(model_dump=lambda mode: {"route": "PASS"}),
        )

    facts = {
        str(t.task_id): (t.kind, t.state, t.updated_at)
        for g in goals.values()
        if not isinstance(g, Exception) and g is not None
        for t in (getattr(g, "live", None) or ())
    }

    def checkpoint(name):
        if name in broken:
            raise ValueError("portfolio.checkpoint_invalid")
        return SimpleNamespace(book_task_id=UUID(BOOK))

    def task(task_id):
        if task_id in broken:
            raise KeyError(task_id)
        return task_id

    def newest_first(limit, before=None):
        if store is not None:
            return store.newest_first(limit, before)
        ids = sorted(goals, reverse=True)
        return ids[:limit], len(ids) > limit

    store = None
    if (
        heads is not None
    ):  # the real store's own rule, over what each goal says of when it was asked
        store = object.__new__(GoalStore)
        store.content, store._asked = SimpleNamespace(root=heads), {}
        store.head = lambda goal_id: (reads.append(("asked", goal_id)), goals[goal_id])[1]

    def last(*_):
        """What an update's last publication says, or why that cannot be read."""
        if latest is not None:
            raise ValueError(latest)
        day = SimpleNamespace(schedule=SimpleNamespace(entry_session=date(2026, 12, 18)))
        return SimpleNamespace(pending_proposal=None, book=day)

    def plan_of(task, current):
        reads.append(("plan", task))
        return SimpleNamespace(checkpoint_hash="checkpoint")

    updates = SimpleNamespace(
        _plan_of=plan_of, _need=lambda _plan, _stage: SimpleNamespace(products=["last"]), _load=last
    )
    history = SimpleNamespace(
        research_updates=lambda: updates,
        final_publication=ResearchHistory.final_publication,
        checkpoint=checkpoint,
    )
    return SimpleNamespace(
        dispatcher=SimpleNamespace(serving_request=_nothing_held, clock=lambda: _at(0, 90)),
        goals=SimpleNamespace(
            store=SimpleNamespace(
                newest_first=newest_first, head=head, attributed=lambda _goal_id: ledger
            ),
            task_facts=lambda task_id: facts.get(str(task_id)),
        ),
        review=SimpleNamespace(
            review_publications=SimpleNamespace(read=review),
        ),
        workspace_session=SimpleNamespace(task_control_registry=SimpleNamespace(task=task)),
        _research_history=lambda: history,
    )


@pytest.fixture(autouse=True)
def said(monkeypatch):
    """The review's word is its owner's; here it says which stances and outcome it was given."""
    given = []

    def word(review, stances, outcome):
        given.append((review["recommendation"]["route"], stances, outcome))
        return {"word": "passed_limited", "slots": {}, "tone": "good"}

    monkeypatch.setattr(workbench_history, "review_verdict", word)
    monkeypatch.setattr(committee, "published_floor", lambda *_: None)
    return given


def _read(host, **query):
    return read_workbench_history(host, {k: [str(v)] for k, v in query.items()})


def _days(count, **kwargs):
    return {_goal_id(day): _goal(day, **kwargs) for day in range(1, count + 1)}


@pytest.mark.proves("product_host.history_says_what_each_request_gave")
def test_each_request_says_its_day_its_result_and_when_it_was_done(said):
    goals = _days(2)
    goals[_goal_id(1)].declaration.kind = "FIRST_USE"
    answer = _read(_host(goals), language="en")
    assert answer["status"] == "HISTORY" and answer["before"] is None
    newest, first = answer["requests"]
    assert (newest["kind"], first["kind"]) == ("DAILY", "FIRST_USE")
    result = newest["result"]
    assert (result["day"], result["held"]) == ("2026-12-16", 102)
    assert result["verdict"] == {"words": "Passed, with limits", "tone": "good"}
    assert (result["waits"], result["unreadable"]) == (None, None)
    assert (result["book"], result["update"]) == (BOOK, str(UUID(int=2))), "where its holdings are"
    assert (newest["started"], newest["ended"]) == (_at(0, 2).isoformat(), _at(20, 2).isoformat())
    assert said == [("PASS", {}, None)] * 2, "the word comes from the review's own owner"


@pytest.mark.proves("product_host.history_says_what_each_request_gave")
@pytest.mark.parametrize("decided", [None, {"outcome": "REVISE"}], ids=["open", "decided"])
def test_a_committee_day_waits_for_its_decision(monkeypatch, said, decided):
    """Its word is the committee's own; until the committee decides, the day has none."""
    floor = SimpleNamespace(name="floor")
    monkeypatch.setattr(committee, "published_floor", lambda *_: floor)
    monkeypatch.setattr(committee, "verdict", lambda *_: decided)
    monkeypatch.setattr(committee, "stances_on_holdings", lambda _floor: {"AAA": ["OBJECT"]})
    [row] = _read(_host(_days(1)))["requests"]
    if decided is None:
        assert row["result"]["waits"] == "COMMITTEE_OPEN" and row["result"]["verdict"] is None
    else:
        assert said == [("PASS", {"AAA": ["OBJECT"]}, "REVISE")] and row["result"]["verdict"]


def _updates(*ends):
    """The updates of a request in its record's order: each its number, its minute, its state."""
    return tuple(_task(number, UPDATE, _at(at, 1), state) for number, at, state in ends)


@pytest.mark.proves("product_host.history_says_what_each_request_gave")
@pytest.mark.parametrize(
    ("tasks", "read", "shown"),
    [
        (_updates((1, 8, "SUCCEEDED"), (50, 10, "FAILED")), None, 1),
        (_updates((50, 10, "FAILED")), None, None),
        (_updates((2, 9, "SUCCEEDED"), (1, 5, "SUCCEEDED")), 1, 2),
        ((), 1, 1),
    ],
    ids=["one failed after", "only one, failed", "an earlier one read again", "read alone"],
)
def test_the_result_is_the_last_update_that_finished(tasks, read, shown):
    """A request that ran two updates gave the later one, whichever it read last; one whose
    record names no finished update gave the one it read; a failed update gave nothing."""
    goal = _goal(1, tasks=tasks)
    goal.references = [
        _reference(
            "EVIDENCE_CRO_EXPORT",
            update_task_id=str(UUID(int=day)),
            review_publication_hash=f"review {day}",
        )
        for day in (1, 2)
    ]
    if read is not None:
        goal.references.append(_reference("RESEARCH_UPDATE_READBACK", task_id=str(UUID(int=read))))
    [row] = _read(_host({_goal_id(1): goal}))["requests"]
    result = row["result"] and (row["result"]["held"], row["result"]["update"])
    assert result == (shown and (100 + shown, str(UUID(int=shown))))


def _heads(root, goals):
    """A head file for each goal, last written in the order given."""
    (root / "heads").mkdir()
    for order, goal_id in enumerate(goals):
        path = root / "heads" / f"{goal_id}.json"
        path.write_bytes(b"chosen by its name")
        os.utime(path, (1_000 + order, 1_000 + order))
    return root


@pytest.mark.proves("product_host.history_opens_only_the_page_it_shows")
@pytest.mark.parametrize(("days", "older"), [(6, 0), (60, 0), (3, 60), (20, 5)])
def test_a_page_opens_its_own_requests_and_no_other(tmp_path, days, older):
    """Its work grows with the page and not with the history: each request's record is opened once
    and its one review. One from before ids named a time keeps its place whichever was written
    last; when it was asked is read once, and only for a page that reaches it."""
    reads = []
    old = {_old_id(day * 7 % 61): _goal(day) for day in range(1, older + 1)}
    heads = _heads(tmp_path, [*reversed(old), *_days(days)])
    host = _host({**old, **_days(days)}, reads=reads, heads=heads)
    wanted = [_goal_id(d) for d in range(days, 0, -1)] + list(reversed(old))
    seen, asked, before = [], [], {}
    while before is not None:
        reads.clear()
        answer = _read(host, **before)
        shown = [UUID(r["goal_id"]) for r in answer["requests"]]
        assert len(shown) <= SHOWN == 20 and [r[1] for r in reads if r[0] == "goal"] == shown
        dated = [r[1] for r in reads if r[0] == "asked"]
        assert not dated or not seen or seen[-1].version == 7, "read again for a later page"
        assert len(reads) == 2 * len(shown) + len(dated)
        assert not dated or any(i.version != 7 for i in shown), "read for a page that shows none"
        seen, asked = seen + shown, asked + dated
        before = {"before": answer["before"]} if answer["before"] else None
        if older:  # a request revised between two pages stays where it stood
            os.utime(heads / "heads" / f"{next(iter(old))}.json", (9_000, 9_000))
    assert seen == wanted, "every request once, newest first"
    assert sorted(asked) == sorted(old)
    assert _read(host, before=_old_id(77))["requests"] == []


@pytest.mark.proves("product_host.history_names_a_record_it_cannot_read")
def test_an_old_request_whose_record_is_lost_stands_last(tmp_path):
    """When it was asked cannot be said, so it moves no other request and is listed all the same."""
    old = {_old_id(9): None, _old_id(1): _goal(1), _old_id(2): _goal(2)}
    rows = _read(_host(old, heads=_heads(tmp_path, old)))["requests"]
    assert [UUID(r["goal_id"]) for r in rows] == [_old_id(2), _old_id(1), _old_id(9)]
    assert rows[-1]["unreadable"] == "goal.head_invalid"


@pytest.mark.proves("product_host.history_names_a_record_it_cannot_read")
def test_a_record_that_cannot_be_read_is_listed_and_says_so():
    """A lost goal, a review that fails its own proof and one of another day: each on its row."""
    goals = _days(4)
    goals[_goal_id(4)] = None
    goals[_goal_id(3)].references[0].request["review_publication_hash"] = "review 1"
    rows = _read(_host(goals, broken={"review 2"}))["requests"]
    assert rows[0] == {"goal_id": str(_goal_id(4)), "unreadable": "goal.head_invalid"}
    assert rows[1]["result"]["unreadable"] and rows[1]["result"]["verdict"] is None
    assert rows[2]["result"]["unreadable"] == "cro_review.publication_tampered"
    assert rows[2]["result"]["held"] is None
    assert rows[3]["result"]["verdict"], "the others are read as before"


@pytest.mark.proves("product_host.history_names_a_record_it_cannot_read")
@pytest.mark.parametrize(
    ("reviewed", "broken", "latest", "code"),
    [
        (False, (), "store.torn", "store.torn"),
        (False, {UUID(int=1)}, None, "research_history.entry_unreadable"),
        (False, {"checkpoint"}, None, "portfolio.checkpoint_invalid"),
        (True, {"checkpoint 1"}, None, "portfolio.checkpoint_invalid"),
    ],
    ids=["its publication", "its Task", "its book", "a reviewed day's book"],
)
def test_a_result_that_cannot_be_read_whole_says_so(reviewed, broken, latest, code):
    """Its owner's code reaches the row, what was read stays, and no book is guessed."""
    host = _host({_goal_id(1): _goal(1, reviewed=reviewed)}, broken=broken, latest=latest)
    [row] = _read(host)["requests"]
    result = row["result"]
    assert result["unreadable"].startswith(code) and result["book"] is None
    assert (result["held"], bool(result["verdict"])) == ((101, True) if reviewed else (None, False))
    assert (result["day"] is None) == (not broken or UUID(int=1) in broken)


@pytest.mark.proves("product_host.history_says_what_each_request_gave")
def test_an_open_request_is_read_from_its_ledger():
    """It names its Tasks so the page can follow them; its update's plan is proved once, for the
    day and the book alike."""
    goal = _goal(3, state="OPEN", reviewed=False)
    goal.live = [_task(31, UPDATE, _at(6, 3)), _task(32, READING, _at(7, 3), "RUNNING")]
    ledger = [
        {"operation": "STATUS", "task_id": str(UUID(int=31))},
        {"operation": "STATUS", "task_id": str(UUID(int=31))},
        {"operation": "STATUS", "task_id": str(UUID(int=32))},
        {"operation": "GOAL_SHOW"},
        {"note": "no operation"},
    ]
    reads = []
    [row] = _read(_host({_goal_id(3): goal}, reads=reads, ledger=ledger))["requests"]
    assert reads == [("goal", _goal_id(3)), ("plan", UUID(int=31))]
    assert (row["state"], row["ended"], row["kind"]) == ("OPEN", None, "DAILY")
    assert row["tasks"] == [str(UUID(int=31)), str(UUID(int=32))]
    assert row["result"] == {
        "day": "2026-12-18",
        "update": str(UUID(int=31)),
        "book": BOOK,
        "held": None,
        "verdict": None,
        "waits": None,
        "unreadable": None,
    }


@pytest.mark.proves("product_host.history_names_a_record_it_cannot_read")
@pytest.mark.parametrize(
    ("query", "code"),
    [
        ({"day": "2026-12-14"}, "workbench.query_field_unknown"),
        ({"goal": str(UUID(int=1))}, "workbench.query_field_unknown"),
        ({"before": "yesterday"}, "local_web.query_parameter_invalid:before"),
        ({"language": "fr"}, "local_web.query_parameter_invalid:language"),
    ],
    ids=["an unknown field", "one request alone", "no request", "an unknown language"],
)
def test_a_question_it_does_not_know_is_refused_by_name(query, code):
    with pytest.raises(LocalWebError, match=code):
        _read(_host({}), **query)
