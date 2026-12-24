"""What Record says of each request, and which records it opens to say so."""

import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID

import pytest

from alphalattice.control.product_host.composition import workbench_history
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


def _goal(day, *, kind="RESEARCH", ended=20, state="COMPLETE", tasks=None):
    """One request of a day: an update after 8 minutes, filings read after 12, done after 20."""
    if tasks is None:
        tasks = (_task(day, UPDATE, _at(8, day)), _task(900 + day, READING, _at(12, day)))
    done = SimpleNamespace(tasks=tasks, checked_at=_at(ended, day))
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
        references=[],
    )


def _published(
    day,
    *,
    before=(0.5, 0.5, 0.0),
    after=(0.5, 0.0, 0.5),
    parent=None,
    settles=(),
    checkpoint="checkpoint",
):
    """An update's last publication: the weights it goes from and to, the publication before it
    and the days whose holdings it settled, each at its day number in basis points."""
    proposal = SimpleNamespace(
        content_hash=f"proposal {day}",
        schedule=SimpleNamespace(entry_session=_at(0, day).date()),
        close_weights=before,
        estimated_weights=after,
        estimated_weight_changes=tuple(a - b for a, b in zip(after, before, strict=True)),
    )
    events = [
        SimpleNamespace(
            phase="OUTCOME_SETTLED",
            proposal_hash=f"proposal {of}",
            net_return_5bps=of / 10_000,
            net_return_10bps=of / 20_000,
        )
        for of in settles
    ]
    entered = SimpleNamespace(phase="ENTRY_SETTLED", proposal_hash=f"proposal {day}")
    return SimpleNamespace(
        content_hash=f"published {day}",
        parent_hash=parent,
        checkpoint_hash=checkpoint,
        pending_proposal=proposal,
        events=[*events, entered],
    )


class _nothing_held:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None


def _host(goals, *, reads=None, ledger=(), broken=(), heads=None, published=None):
    """A Host over these goals, by id. It counts each record it opens in `reads`; `heads` holds a
    file for each goal, chosen from by the goal store's own rule; `published` holds what each
    day's update published, a plain one where it names none, and those between two days by their
    own hash; a record in `broken` cannot be read."""
    reads = [] if reads is None else reads

    def head(goal_id):
        reads.append(("goal", goal_id))
        found = goals.get(goal_id)
        if isinstance(found, Exception):
            raise found
        return found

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

    def opened(name):
        """A publication, or why it cannot be read: an update's last one, or one named by hash."""
        if isinstance(name, str):
            reads.append(("between", name))
        else:
            name = name.int
        if name in broken:
            raise ValueError("store.torn")
        return (published or {}).get(name) or _published(name, checkpoint=f"checkpoint {name}")

    def plan_of(task, current):
        reads.append(("plan", task))
        return SimpleNamespace(checkpoint_hash="checkpoint", update=task)

    updates = SimpleNamespace(
        _plan_of=plan_of,
        _need=lambda plan, _stage: SimpleNamespace(products=[plan.update]),
        _load=lambda _kind, name, _of: opened(name),
        store=SimpleNamespace(load_decision_update=opened),
    )
    history = SimpleNamespace(
        research_updates=lambda: updates,
        updates=lambda: updates,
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
        workspace_session=SimpleNamespace(task_control_registry=SimpleNamespace(task=task)),
        _research_history=lambda: history,
    )


@pytest.fixture(autouse=True)
def cost(monkeypatch):
    """The cost a side the saved book was run at, in basis points; each read of it is counted."""
    asked = []
    monkeypatch.setattr(
        workbench_history, "book_cost", lambda _operations, book: asked.append(book) or "5"
    )
    return asked


def _read(host, **query):
    return read_workbench_history(host, {k: [str(v)] for k, v in query.items()})


def _days(count, **kwargs):
    return {_goal_id(day): _goal(day, **kwargs) for day in range(1, count + 1)}


@pytest.mark.proves("product_host.history_says_what_each_request_gave")
def test_each_request_says_its_day_what_it_did_and_when_it_was_done():
    goals = _days(2)
    goals[_goal_id(1)].declaration.kind = "FIRST_USE"
    bought = _published(2, before=(0.5, 0.5, 0.0, 0.0), after=(0.4, 0.0, 0.3, 0.3))
    answer = _read(_host(goals, published={2: bought}))
    assert answer["status"] == "HISTORY" and answer["before"] is None
    newest, first = answer["requests"]
    assert (newest["kind"], first["kind"]) == ("DAILY", "FIRST_USE")
    assert newest["result"] == {
        "day": "2026-12-16",
        "update": str(UUID(int=2)),
        "book": BOOK,
        "bought": 2,
        "sold": 1,
        "net": None,
        "unreadable": None,
    }, "a holding whose weight alone moved was neither bought nor sold"
    assert (newest["started"], newest["ended"]) == (_at(0, 2).isoformat(), _at(20, 2).isoformat())


@pytest.mark.proves("product_host.history_says_what_a_days_holdings_came_to")
def test_a_day_says_the_result_a_later_update_settled_of_its_own_proposal(cost):
    """At its book's own cost, whether the next day settled it or a session between the two; a
    day not settled yet, and one whose settlement belongs to another proposal, says none."""
    published = {
        5: _published(5, parent="published 4", settles=(40,)),
        4: _published(4, parent="between b"),
        "between b": _published(33, parent="between a", settles=(2,)),
        "between a": _published(32, parent="published 2", settles=(1,)),
        2: _published(2, parent="published 1"),
        1: _published(1, parent="published 0"),
    }
    reads, goals = [], _days(5)
    del goals[_goal_id(3)]
    rows = _read(_host(goals, published=published, reads=reads))["requests"]
    assert [row["result"]["net"] for row in rows] == [None, None, 0.0002, 0.0001]
    walked = [name for kind, name in reads if kind == "between"]
    assert walked == ["between b", "between a"], "nothing before the page's own days is opened"
    assert cost == [BOOK], "a book's cost is read once"


@pytest.mark.proves("product_host.history_says_what_a_days_holdings_came_to")
def test_the_first_day_of_an_older_page_is_settled_by_the_page_before(tmp_path):
    published = {
        day: _published(day, parent=f"published {day - 1}", settles=(day - 1,))
        for day in range(1, SHOWN + 3)
    }
    goals = _days(SHOWN + 2)
    host = _host(goals, published=published, heads=_heads(tmp_path, goals))
    newest = _read(host)
    assert newest["requests"][0]["result"]["net"] is None
    older = _read(host, before=newest["before"])["requests"]
    assert [row["result"]["net"] for row in older] == [0.0002, 0.0001]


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
    if read is not None:
        goal.references.append(_reference("RESEARCH_UPDATE_READBACK", task_id=str(UUID(int=read))))
    [row] = _read(_host({_goal_id(1): goal}))["requests"]
    result = row["result"]
    assert (result and result["update"]) == (shown and str(UUID(int=shown)))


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
    and its one publication. One from before ids named a time keeps its place whichever was written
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
        assert (
            len(shown) <= SHOWN == 20
            and [r[1] for r in reads if r[0] == "goal"][-len(shown) or None :] == shown
        )
        dated = [r[1] for r in reads if r[0] == "asked"]
        assert not dated or not seen or seen[-1].version == 7, "read again for a later page"
        told = len(shown) + bool(before)  # with the last day before it, which settles its first
        assert len(reads) == 2 * told + len(dated)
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
    """A lost goal, a lost Task, a publication that fails its own proof, a book's record and a
    session between two days: each on its row, with what was read; no book is guessed."""
    goals = _days(6)
    goals[_goal_id(6)] = None
    published = {
        2: _published(2, parent="between"),
        1: _published(1),
    }
    host = _host(goals, published=published, broken={UUID(int=5), 4, "between"})
    rows = _read(host)["requests"]
    assert rows[0] == {"goal_id": str(_goal_id(6)), "unreadable": "goal.head_invalid"}
    codes = [row["result"]["unreadable"] for row in rows[1:]]
    assert codes[0].startswith("research_history.entry_unreadable")
    assert codes[1:] == ["store.torn", None, "store.torn", None]
    assert [row["result"]["day"] is None for row in rows[1:]] == [True, True, False, False, False]
    assert rows[4]["result"]["bought"] == 1, "what the day did is its own record's to say"
    [row] = _read(_host(_days(1), broken={"checkpoint"}))["requests"]
    assert row["result"]["unreadable"] == "portfolio.checkpoint_invalid"
    assert (row["result"]["book"], row["result"]["bought"]) == (None, 1)


@pytest.mark.proves("product_host.history_says_what_each_request_gave")
def test_an_open_request_is_read_from_its_ledger():
    """It names its Tasks so the page can follow them; its update's plan is proved once, for the
    day and the book alike."""
    goal = _goal(3, state="OPEN")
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
    assert row["result"]["update"] == str(UUID(int=31))


@pytest.mark.proves("product_host.history_names_a_record_it_cannot_read")
@pytest.mark.parametrize(
    ("query", "code"),
    [
        ({"day": "2026-12-14"}, "workbench.query_field_unknown"),
        ({"goal": str(UUID(int=1))}, "workbench.query_field_unknown"),
        ({"before": "yesterday"}, "local_web.query_parameter_invalid:before"),
        ({"language": "en"}, "workbench.query_field_unknown"),
    ],
    ids=["an unknown field", "one request alone", "no request", "a language"],
)
def test_a_question_it_does_not_know_is_refused_by_name(query, code):
    with pytest.raises(LocalWebError, match=code):
        _read(_host({}), **query)
