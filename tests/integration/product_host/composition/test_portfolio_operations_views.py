"""Which date Home shows, and what it says of one whose review is not finished."""

import json
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import partial
from http import HTTPStatus
from threading import get_ident
from types import SimpleNamespace
from uuid import UUID

import pytest

from alphalattice.control.product_host.composition import (
    committee,
    day_facts,
    portfolio_operations_views,
    research_delivery,
    research_history,
    workbench_review,
)
from alphalattice.control.product_host.composition.local_web_session import read_workbench_today
from alphalattice.control.product_host.composition.portfolio_operations_views import (
    PortfolioOperationsViews,
)
from alphalattice.interface.local_application.person_report import Reading
from alphalattice.interface.local_application.record_report import why_said
from alphalattice.interface.local_application.web import (
    LocalWebApplication,
    LocalWebError,
    LocalWebResponse,
    LocalWebService,
    report_policy,
)
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    portfolio_update_positions,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.static import format_book_weight
from tests._support.identity_fixtures import fixture_digest
from tests._support.listed_company import CHINESE, ENGLISH, ROWS, reviewer
from tests.integration.portfolio_strategy_lab.test_updated_recommendation_review import (
    seed_update,
)
from tests.portfolio_strategy_lab.activation_review_support import (
    activation_review_host,
    daily_inputs,
)
from tests.portfolio_strategy_lab.host_requests import _json
from tests.portfolio_strategy_lab.node_runner import run_node

TEST_SOURCE = "src/alphalattice/control/product_host/composition/portfolio_operations_views.py"


def _book(name: str, session: str, final: bool = True, of: str = "saved") -> dict[str, object]:
    book = {"update_task_id": name, "update_publication_hash": name}
    said = {"positions_session": session, "final_delivery": final, "task_id": name}
    said |= {"recorded_at": f"{session}T12:00:00+00:00", "decision_sessions": []}
    return {"book": book, "strategy_package_id": "STRATEGY", "checkpoint_hash": of, **said}


def _stopped(name: str, decides: str, of: str = "saved") -> dict[str, object]:
    """An update that never brought the positions its session was to decide."""
    said = {"status": "BLOCKED", "failure_code": DOUBT, "decision_sessions": [decides]}
    return _book(name, decides, of=of) | {"positions_session": None, "final_delivery": None} | said


DOUBT = "data.truth_review_required"


def _lost(kind, admitted=None, ended=None):
    """A record History could not read, as it lists one: a Task's says when it was admitted, and
    when it ended once it has."""
    at = (
        {}
        if admitted is None
        else {"recorded_at": f"{admitted}T12:00:00.5+00:00", "ended_at": None}
    )
    if ended is not None:
        at["ended_at"] = f"{ended}T12:00:00.5+00:00"
    return {"kind": kind, "failure_code": f"store.lost_{kind.lower()}", **at}


LOST_REVIEW, UPDATE = _lost("CRO_REVIEW"), "portfolio_public_watermark_advancement"


def _asked(
    books,
    reviewed,
    still_open,
    day,
    monkeypatch,
    of=None,
    update=None,
    begun=(),
    owed=True,
    web=False,
    at_work=(),
    refused=(),
    publication=None,
):
    """Ask for a day over what History lists; the first screen is its book's. `begun` names the
    updates whose review road was approved, `at_work` the accounts that run, the one that has run
    longest last, and `refused` those of them whose schedule could not run a day."""
    lost = [book for book in books if "kind" in book]
    books = [book for book in books if "kind" not in book]
    listed = [
        *({**book, "kind": "CONTINUOUS_UPDATE"} for book in books),
        *({"kind": "CRO_REVIEW", "book": {"update_publication_hash": name}} for name in reviewed),
    ]
    asked = []

    def listing(*, limit):
        asked.append(limit)
        return {"entries": listed, "blocked_entries": lost}

    read = []

    def published_floor(_store, task, _hash):
        read.append((task, _hash))
        return task

    monkeypatch.setattr(committee, "published_floor", published_floor)
    monkeypatch.setattr(committee, "verdict", lambda name, _now: None if name in still_open else {})
    host = SimpleNamespace(
        dispatcher=SimpleNamespace(serving_request=_nothing_held, clock=lambda: NOW),
        goals=SimpleNamespace(store=None),
        roads=SimpleNamespace(
            ledger=SimpleNamespace(update_road=lambda task: object() if task in begun else None)
        ),
        activations=SimpleNamespace(running=lambda: [*map(_of, at_work)]) if at_work else None,
        automation=SimpleNamespace(
            refused_days=lambda: {name: {"outcome": {}} for name in refused}
        ),
        workspace_manifest=SimpleNamespace(
            decision_updates=[
                SimpleNamespace(strategy_package_id=_of(name), checkpoint_hash=name)
                for name in at_work
            ]
        ),
        _research_history=lambda: SimpleNamespace(
            listing=listing,
            checkpoint=lambda named: _sealed(
                named, *([NOW - timedelta(days=at_work.index(named))] if named in at_work else [])
            ),
        ),
        _first_screen=lambda entry, standing, review, _language, _now, floor: {
            "floor": floor(*entry["book"].values()),
            "selector": entry["book"],
            "earlier_update": None,
            "owed": owed,
            "waits": "an update brings it",
            "book": entry["book"]["update_task_id"],
            "date": entry["positions_session"],
            "review": standing,
            "reviewed": review is not None,
            **{"compared": True, "counts": {"NEW": 1}, "verdict": None, "late": []},
        },
    )
    if web:
        host.today = lambda day, language, **asked: PortfolioOperationsViews.today(
            host, day, language, **asked
        )
        fields = {"date": [day]} if day else {}
        if publication is not None:
            fields |= {"update": [update], "update_publication_hash": [publication]}
        answer = read_workbench_today(host, fields)
    else:
        answer = PortfolioOperationsViews.today(host, day, "en", of, update)
    assert asked == [None], "History is asked once, for every entry"
    assert len(read) == len(set(read)), "and each committee once"
    return answer


def _of(account):
    """The strategy an account is of: `old#2` is the second one of `old`."""
    return account.partition("#")[0]


def _sealed(checkpoint, activated_at=None):
    return SimpleNamespace(
        book_task_id=_of(checkpoint), history_hash=checkpoint, activated_at=activated_at
    )


def _counted(read, reads, asking):
    """`read`, its calls by this test's own thread counted; the Host's other threads are not."""

    def counted(*args, **named):
        reads[read.__name__] += get_ident() == asking
        return read(*args, **named)

    return counted


class _nothing_held:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None


NOW = datetime(2026, 12, 17, tzinfo=UTC)
READING, HASH = Reading(), fixture_digest("a day's publication")
MON, TUE, WED = "2026-12-14", "2026-12-15", "2026-12-16"
TWO_DAYS = [_book("tue", TUE), _book("mon", MON)]


def _damaged_update(dated):
    task = str(UUID(int=42))
    row = _lost(UPDATE, MON, MON) | {
        "entry_id": f"task:{task}",
        "record_id": f"task:{task}",
        "task_id": task,
    }
    kept = [SimpleNamespace(update_subject=SimpleNamespace(update_task_id=task, entry_session=MON))]
    research_history._bind_unread_dates([row], {}, kept if dated else [])
    return row


NONE, DELIVERED = (None, None, False), ("DELIVERED", None, True)


@pytest.mark.proves("product_host.today_is_the_latest_delivered_day")
@pytest.mark.parametrize(
    ("books", "reviewed", "still_open", "day", "shown", "standing", "newer", "on_its_page"),
    [
        (TWO_DAYS, "tue mon", "", None, "tue", "DELIVERED", None, True),
        (TWO_DAYS, "mon", "", None, "mon", "DELIVERED", (TUE, "REVIEW_UNFINISHED"), False),
        (TWO_DAYS, "tue mon", "tue", None, "mon", "DELIVERED", (TUE, "COMMITTEE_OPEN"), False),
        (TWO_DAYS, "mon", "", TUE, "tue", "REVIEW_UNFINISHED", None, True),
        (TWO_DAYS, "tue mon", "", MON, "mon", "DELIVERED", None, False),
        (TWO_DAYS, "", "", None, "tue", "REVIEW_UNFINISHED", None, True),
        (TWO_DAYS[::-1], "tue mon", "", None, "tue", "DELIVERED", None, False),
        (TWO_DAYS[::-1], "tue mon", "", MON, "mon", "DELIVERED", None, False),
        (
            [_book("part", WED, final=False), *TWO_DAYS],
            "tue",
            "",
            None,
            "tue",
            "DELIVERED",
            None,
            True,
        ),
        ([_book("again", TUE), *TWO_DAYS], "again tue", "", None, "again", "DELIVERED", None, True),
        (TWO_DAYS, "tue mon", "", WED, None, None, None, False),
        ([], "", "", None, None, None, None, False),
        ([*TWO_DAYS, LOST_REVIEW], "mon", "", None, "store.lost_cro_review", None, None, False),
        ([*TWO_DAYS, LOST_REVIEW], "mon", "", TUE, "store.lost_cro_review", None, None, False),
        ([*TWO_DAYS, LOST_REVIEW], "tue", "", None, "tue", "DELIVERED", None, True),
        ([*TWO_DAYS, _lost(UPDATE, WED)], "tue mon", "", None, f"store.lost_{UPDATE}", *NONE),
        ([*TWO_DAYS, _lost(UPDATE, WED)], "tue mon", "", WED, f"store.lost_{UPDATE}", *NONE),
        ([*TWO_DAYS, _lost(UPDATE, WED)], "tue mon", "", TUE, "tue", "DELIVERED", None, True),
        ([*TWO_DAYS, _lost(UPDATE, MON, MON)], "tue mon", "", None, "tue", *DELIVERED),
        ([*TWO_DAYS, _lost(UPDATE, MON, WED)], "tue mon", "", None, f"store.lost_{UPDATE}", *NONE),
        ([*TWO_DAYS, _lost(UPDATE, MON)], "tue mon", "", None, f"store.lost_{UPDATE}", *NONE),
        ([*TWO_DAYS, _lost("research_experiment", WED)], "tue", "", None, "tue", *DELIVERED),
        ([_book("tue", TUE), _damaged_update(True)], "tue", "", None, "tue", *DELIVERED),
        ([_book("tue", TUE), _damaged_update(False)], "tue", "", None, "tue", *DELIVERED),
    ],
    ids=[
        "the latest delivered",
        "a newer book is not reviewed yet",
        "a newer book's committee is open",
        "an unfinished day by its name",
        "an older day by its name",
        "nothing delivered yet",
        "an older day computed later",
        "that older day by its name, though computed last",
        "a book its Task has not finished",
        "a day computed twice",
        "a day without a book",
        "no book at all",
        "the latest day's review cannot be read",
        "a named day's review cannot be read",
        "a review of another day cannot be read",
        "a later update cannot be read",
        "the named day's update cannot be read",
        "a day by its name though a later update cannot be read",
        "an update that had ended before cannot be read",
        "one that began before and ended after cannot be read",
        "one that began before and still runs cannot be read",
        "a study cannot be read",
        "the damaged day has an intact dated review",
        "the damaged day has only its Task identity",
    ],
)
def test_home_shows_the_latest_delivered_day_or_the_day_named(
    books, reviewed, still_open, day, shown, standing, newer, on_its_page, monkeypatch
):
    if str(shown).startswith("store."):  # never another day in its place, nor one unreviewed
        with pytest.raises(ValueError, match=shown):
            _asked(books, reviewed.split(), still_open.split(), day, monkeypatch)
        return
    answer = _asked(books, reviewed.split(), still_open.split(), day, monkeypatch)
    if shown is None:
        assert (answer["status"], answer["date"]) == ("NO_BOOK", day)
        assert day or set(answer) == {"status", "date"}, "no day at all says nothing of one"
        return
    assert (answer["book"], answer["review"]) == (shown, standing)
    assert answer["reviewed"] is (shown in reviewed.split())
    if tomb := next((row for row in books if row.get("entry_id")), None):
        known = tomb.get("positions_sessions", [])
        assert answer["days"] == [TUE, *known]
        [damage] = answer["damage"]
        assert damage["dates"] == known and damage["id"] == tomb["record_id"]
        assert damage["ended_at"] == tomb["ended_at"]
        assert damage["command"].endswith("history list --entry " + tomb["entry_id"])
        refused = _asked(books, reviewed.split(), [], MON, monkeypatch, web=True)
        assert refused["status"] == "REFUSED" and refused["refused"] == tomb["failure_code"]
        assert refused["date"] == MON and refused["damage"] == [damage]

    assert answer["earlier_update"] == (None if on_its_page else shown), "any other, by its update"
    owed = (True, "an update brings it") if on_its_page else (False, "")
    assert (answer["owed"], answer["waits"]) == owed, "of any other, a later one came"
    coming = _asked(books, reviewed.split(), still_open.split(), day, monkeypatch, owed=False)
    assert coming["waits"] == owed[1], "nor does any other name the day that brings a result"
    named = answer.get("newer")
    assert (named and (named["date"], named["review"])) == newer


@pytest.mark.proves("product_host.a_review_not_begun_is_not_called_unfinished")
@pytest.mark.parametrize("day", [None, TUE], ids=["beside the day shown", "on its own page"])
@pytest.mark.parametrize("begun", [("tue",), ()], ids=["begun", "not begun"])
def test_a_day_without_its_review_says_whether_one_was_begun(day, begun, monkeypatch):
    answer = _asked(TWO_DAYS, ["mon"], [], day, monkeypatch, begun=begun)
    said = answer["newer"] if day is None else answer
    assert (said["review"], said["review_begun"]) == ("REVIEW_UNFINISHED", bool(begun))
    assert day is not None or "review_begun" not in answer, "a day delivered has had its review"


def _by(name, session):
    return _book(f"{name}-{session[-2:]}", session, of=name) | {"strategy_package_id": _of(name)}


@pytest.mark.proves("product_host.every_strategy_at_work_stands_on_the_first_page")
@pytest.mark.parametrize(
    ("running", "books", "shown", "days"),
    [
        (("new", "old"), [("new", TUE), ("old", MON)], "old-14", {"old": MON, "new": TUE}),
        (("new", "old"), [("new", TUE)], "new-15", {"old": None, "new": TUE}),
        (("new", "old"), [], None, {"old": None, "new": None}),
        (("old",), [("old", MON)], "old-14", None),
        (
            ("third", "new", "old"),
            [("third", WED), ("gone", WED), ("new", TUE), ("old", MON)],
            "old-14",
            {"old": MON, "new": TUE, "third": WED},
        ),
        (("new", "old#2"), [("new", TUE), ("old", WED)], "new-15", {"old": None, "new": TUE}),
        (("new#2", "old#2"), [("new", TUE), ("old", MON)], None, {"old": None, "new": None}),
        (("old#2",), [("old", MON)], None, {"old": None}),
        (("old#2",), [("old#2", TUE), ("old", MON)], "old#2-15", None),
    ],
    ids=[
        *("the later one first", "one waits", "both wait", "one alone", "three and one stopped"),
        *("one put to work again", "both put to work again", "the only one put to work again"),
        "the only one with a day since",
    ],
)
def test_the_first_page_lists_every_strategy_at_work(running, books, shown, days, monkeypatch):
    """The longest at work first, and the day below is its own whatever another published since. A
    strategy put to work again has another account: a day of its earlier one is none of its own."""
    answer = _asked([_by(*one) for one in books], (), (), None, monkeypatch, at_work=running)
    assert answer.get("book") == shown
    rows = answer.get("at_work")
    assert (rows and {row["strategy_package_id"]: row["date"] for row in rows}) == days
    assert days is None or [row["strategy_package_id"] for row in rows] == [
        *map(_of, running[::-1])
    ]


@pytest.mark.proves("product_host.every_strategy_at_work_stands_on_the_first_page")
def test_what_holds_one_strategy_back_stands_in_its_own_row(monkeypatch):
    """A day that cannot be read and a refused day are the one's alone; the other's day shows."""
    books = [_by("new", TUE), _by("old", MON), _lost(UPDATE, WED) | {"strategy_package_id": "old"}]
    answer = _asked(
        books, ["new-15"], (), None, monkeypatch, at_work=("new", "old"), refused=("old",)
    )
    old, new = answer["at_work"]
    assert (old["unread"], old["date"]) == (f"store.lost_{UPDATE}", None) and old["refused_day"]
    assert (new["unread"], new["date"], new["review"]) == (None, TUE, "DELIVERED")
    assert new["refused_day"] is None and answer["book"] == "new-15"


@pytest.mark.proves("product_host.every_strategy_at_work_stands_on_the_first_page")
@pytest.mark.parametrize("asked", [None, "old"], ids=["nothing-named", "by-its-name"])
@pytest.mark.parametrize(
    ("of", "sealed", "refused"),
    [
        ("old", "old", False),
        ("gone", "gone", False),
        ("old", "old#2", True),
        ("old", None, True),
        (None, None, True),
    ],
    ids=["its-earlier-account", "one-gone", "its-own", "whose-is-not-told", "nothing-told"],
)
def test_with_no_day_yet_only_a_lost_day_of_theirs_refuses(of, sealed, refused, asked, monkeypatch):
    """Two put to work again, neither with a day: what an earlier account lost is not theirs."""
    lost = _lost(UPDATE, WED) | {"strategy_package_id": of, "checkpoint_hash": sealed}
    call = partial(_asked, [_by("old", MON), lost], (), (), None, monkeypatch, asked)
    if refused:
        with pytest.raises(ValueError, match=f"store.lost_{UPDATE}"):
            call(at_work=("new#2", "old#2"))
        return
    answer = call(at_work=("new#2", "old#2"))
    if asked is None:
        assert answer["status"] == "NO_BOOK"
        assert [(row["date"], row["unread"]) for row in answer["at_work"]] == [(None, None)] * 2


@pytest.mark.proves("product_host.every_strategy_at_work_stands_on_the_first_page")
@pytest.mark.parametrize(
    ("asked", "days", "running", "told"),
    [
        ({"update": "new-16"}, [WED, TUE], True, True),
        ({"of": "new"}, [WED, TUE], True, True),
        ({"update": "new-15"}, [WED, TUE], True, False),
        ({"of": "old"}, [TUE], True, True),
        ({"update": "old-14"}, [MON], False, False),
    ],
    ids=[
        *("its last day", "by its name", "a day before it", "the other by its name"),
        "a day of its earlier account",
    ],
)
def test_a_strategys_day_is_told_by_its_own_account(asked, days, running, told, monkeypatch):
    """A limit moved since is told on each one's own last day, whatever another delivered later."""
    moved = "alphalattice.control.product_host.limits.owner_limits.moved_since"
    monkeypatch.setattr(moved, lambda _planned, _language: ["a limit"])
    books = [_by("new", WED), _by("new", TUE), _by("old#2", TUE), _by("old", MON)]
    names = [str(b["book"]["update_task_id"]) for b in books]
    answer = _asked(
        *(books, names, (), None, monkeypatch, asked.get("of"), asked.get("update")),
        at_work=("new", "old#2"),
    )
    assert (answer["days"], answer["running"]) == (days, running)
    assert ("limits_moved" in answer) is told


TWO_BOOKS = [
    _book("new-wed", WED, of="new"),
    _book("new-tue", TUE, of="new"),
    _book("old-tue", TUE, of="old"),
    _book("old-mon", MON, of="old"),
]


@pytest.mark.proves("product_host.today_is_the_latest_delivered_day")
@pytest.mark.parametrize(
    ("of", "day", "shown", "days", "on_its_page"),
    [
        (None, None, "new-wed", [WED, TUE], True),
        ("old", None, "old-tue", [TUE, MON], True),
        ("old", TUE, "old-tue", [TUE, MON], True),
        ("old", MON, "old-mon", [TUE, MON], False),
        ("new", TUE, "new-tue", [WED, TUE], False),
        ("old", WED, None, [TUE, MON], None),
        ("never run", None, None, None, None),
    ],
    ids=[
        "any book's latest",
        "a replaced book's own latest",
        "a day both ran",
        "a day before its last",
        "the other's on that day",
        "a day only the other ran",
        "a book that never ran",
    ],
)
def test_a_saved_books_day_is_its_own_whatever_else_ran_on_it(
    of, day, shown, days, on_its_page, monkeypatch
):
    names = [str(book["book"]["update_task_id"]) for book in TWO_BOOKS]
    answer = _asked(TWO_BOOKS, names, [], day, monkeypatch, of)
    if shown is None:
        assert (answer["status"], answer["date"]) == ("NO_BOOK", day)
        assert answer.get("days") == days
        return
    assert (answer["book"], answer["days"]) == (shown, days)
    assert answer["earlier_update"] == (None if on_its_page else shown)


@pytest.mark.proves("product_host.today_is_the_latest_delivered_day")
@pytest.mark.parametrize(
    ("books", "reviewed", "asked", "shown", "latest"),
    [
        (TWO_BOOKS, "all", {}, "new-wed", True),
        (TWO_BOOKS, "all", {"update": "old-tue"}, "old-tue", False),
        (TWO_BOOKS, "all", {"update": "new-tue"}, "new-tue", False),
        (TWO_BOOKS, "all", {"day": TUE}, "new-tue", False),
        (TWO_BOOKS, "all", {"update": "new-wed"}, "new-wed", True),
        (TWO_BOOKS, "all", {"day": WED}, "new-wed", True),
        (TWO_BOOKS, "all", {"of": "old"}, "old-tue", False),
        (TWO_BOOKS, "new-tue", {"day": WED}, "new-wed", False),
        (TWO_BOOKS, "new-tue", {"day": TUE}, "new-tue", True),
        (TWO_BOOKS, "all", {"update": "old-tue", "day": MON}, None, None),
        ([*TWO_DAYS, _lost(UPDATE, WED)], "tue mon", {"day": TUE}, "tue", False),
        ([*TWO_DAYS, LOST_REVIEW], "mon", {"day": MON}, "mon", False),
    ],
    ids=[
        "nothing named",
        "an update beside another book's of that day",
        "that other one",
        "that day alone, which is the newest book's",
        "the latest one by its update",
        "the latest one by its day",
        "a book whose own latest is not the workspace's",
        "a newer day not delivered yet",
        "the delivered day before it",
        "an update that is not of the day named",
        "a later update that cannot be read",
        "a later day's review that cannot be read",
    ],
)
def test_a_day_says_whether_it_is_the_one_an_unnamed_ask_answers(
    books, reviewed, asked, shown, latest, monkeypatch
):
    """An address keeps the day it names unless the unnamed one opens that same update."""
    names = [str(b["book"]["update_task_id"]) for b in books if "book" in b]
    reviews = names if reviewed == "all" else reviewed.split()
    day = asked.get("day")
    answer = _asked(books, reviews, [], day, monkeypatch, asked.get("of"), asked.get("update"))
    if shown is None:
        assert answer["said"] == "The positions of Dec 14 are in another update"
        return
    assert (answer["book"], answer["latest"]) == (shown, latest)


@pytest.mark.proves("product_host.today_is_the_latest_delivered_day")
def test_a_link_to_an_intermediate_publication_opens_its_own_day(monkeypatch):
    """One Task brought two publications; its hash selects the intermediate despite the date."""
    task = str(UUID(int=12))
    first, final = fixture_digest("intermediate day"), fixture_digest("final day")
    entries = [
        _book(task, TUE) | {"book": {"update_task_id": task, "update_publication_hash": final}},
        _book(task, MON, final=False)
        | {"book": {"update_task_id": task, "update_publication_hash": first}},
    ]
    shown = _asked(
        entries, [first, final], [], TUE, monkeypatch, update=task, web=True, publication=first
    )
    assert (shown["date"], shown["earlier_update"], shown["latest"]) == (MON, task, False)
    assert shown["selector"]["update_publication_hash"] == first
    assert shown["days"] == [TUE, MON]
    with pytest.raises(ValueError, match=r"portfolio_update\.publication_not_bound_to_task"):
        _asked(entries, [], [], TUE, monkeypatch, update=task, web=True, publication=HASH)


@pytest.mark.proves("product_host.a_day_without_positions_says_why")
def test_a_day_whose_update_stopped_names_the_reason_and_the_work_that_holds_it(monkeypatch):
    """The work is the goal the update ran for, else the update itself, and the reason the one the
    research log gives."""
    updates = [_stopped("stopped", TUE), *TWO_DAYS]
    reason = why_said({"state": "stopped", "reason_code": DOUBT, "reason": None}, "day", "en")
    told = {"status": "NO_BOOK", "date": WED, "days": [TUE, MON], "ask": ""}
    told |= {"said": "The update for Dec 16 was interrupted", "why": reason}
    monkeypatch.setattr(day_facts, "opened_log", lambda: None)
    assert reason, "never without one"
    assert _asked(updates, ["tue"], [], WED, monkeypatch) == told | {"work": "stopped"}
    monkeypatch.setattr(day_facts, "opened_log", lambda: ("the log", "its workspace"))
    monkeypatch.setattr(day_facts, "goals_of", lambda _log, tasks: dict.fromkeys(tasks, "its goal"))
    assert _asked(updates, ["tue"], [], WED, monkeypatch) == told | {"work": "its goal"}


@pytest.mark.proves("product_host.a_day_without_positions_says_why")
def test_a_day_only_another_books_update_was_to_bring_waits_for_one_of_its_own(monkeypatch):
    installed = {"strategy_package_id": "BALANCED_G2_G6_EQUAL_CAPITAL"}
    updates = [book | installed for book in (_stopped("stopped", TUE, of="new"), *TWO_DAYS)]
    said = _asked(updates, ["tue"], [], WED, monkeypatch, "saved")
    assert (said["said"], said["why"], said["work"]) == (
        "Dec 16 not updated yet",
        "",
        None,
    )
    assert said["ask"] == "Update Trend Rebound to the latest trading day"


@pytest.mark.proves("product_host.today_is_the_latest_delivered_day")
def test_a_day_is_composed_once_until_its_words_change(monkeypatch):
    """Its digests hold it, a language at a time, until its entry opens; a day whose committee
    still talks is composed without what the members have said."""
    composed, opened = [], {**_book("tue", TUE)["book"], "session": ("vendor", "session")}
    ahead = []
    realized = {"source_book_task_id": "book", "publication_hash": HASH}
    said = SimpleNamespace(messages=[{"id": "first"}], opened=opened)
    opens = {"schedule": {"entry_open_at": (NOW + timedelta(hours=1)).isoformat()}}
    snapshot = {"sections": {"positions": {"value": opens}, "evidence_cro": {}}}

    def compose(**parts):
        composed.append(parts)
        return snapshot, replace(READING, companies=ENGLISH)

    views = portfolio_operations_views
    monkeypatch.setattr(research_delivery, "update_delivery", compose)
    line = [
        {"date": day, "ours": n / 100, "index": 0.0} for n, day in enumerate(["12-14", "12-15"])
    ]
    known = {"result": {"line": line}, "first": "2026-12-17", "picked": "2026-12-15"}
    known |= {"due": NOW + timedelta(hours=3), "chosen": {}, "sectors": {}, "listed": {}}
    known["put_off"] = []
    facts = iter([known])  # and no second read
    monkeypatch.setattr(workbench_review, "workbench_review", lambda *_: None)
    monkeypatch.setattr(day_facts, "day_facts", lambda *parts: parts[-1] is running and next(facts))
    monkeypatch.setattr(
        views,
        "first_screen",
        lambda _, reading: SimpleNamespace(
            answer=lambda: {
                "verdict": reading.language,
                "names": reading.companies,
                "compared": None,
                "holdings": [],
                "counts": {},
                "top": {"now": "0.0%", "before": ""},
            }
        ),
    )
    running, sealed_books = SimpleNamespace(book_task_id="book"), []
    host = SimpleNamespace(
        day_shown=lambda: ahead.append(len(composed)),
        todays={},
        readbacks=SimpleNamespace(read=lambda _key, compose: compose()),
        _published_day=lambda book, _floor: str(book.update_task_id),
        _research_history=lambda: SimpleNamespace(
            checkpoint=lambda sealed: sealed_books.append(sealed) or running
        ),
        _delivery_parts=lambda *_, positions, floor, day: {
            "day": day,
            "committee": ["a word"],
            "floor": said,
            "readback": {
                "realized_performance": realized,
                "position_rows": ROWS,
                "publication": {"checkpoint_hash": "sealed"},
            },
            "put_off": [],
            "review": reviewer(),
        },
    )
    host._day_facts = partial(PortfolioOperationsViews._day_facts, host)
    entry = {**_book("tue", TUE), "strategy_package_id": "BOOK"}
    entry["book"] = {
        "update_task_id": str(UUID(int=1)),
        "update_publication_hash": HASH,
        "position_basis": "CONDITIONAL_ESTIMATE",
    }
    review = {"review_publication_hash": HASH, "recorded_at": "2026-12-15T20:00:00+00:00"}

    def ask(standing, language, at=NOW):
        return PortfolioOperationsViews._first_screen(
            host, entry, standing, review, language, at, lambda *_: said
        )

    assert [ask("DELIVERED", tongue)["verdict"] for tongue in ("en", "zh", "en")] == [
        "en",
        "zh",
        "en",
    ]
    assert [ask("DELIVERED", tongue)["names"] for tongue in ("en", "zh")] == [ENGLISH, CHINESE]
    assert [parts["floor"] is said for parts in composed] == [True, True], "once a language"
    assert {parts["day"] for parts in composed} == {str(UUID(int=1))}, "read as published"
    assert "read_left_out" not in composed[0], "whom a data fault kept out comes with the companies"
    assert ask("COMMITTEE_OPEN", "en")["verdict"] is None
    assert (composed[-1]["committee"], composed[-1]["floor"]) == (None, None)
    opened = ask("DELIVERED", "en", NOW + timedelta(hours=2))
    assert opened["book_task_id"] == "book" and "file" not in opened
    assert len(composed) == 4, "its entry opened, so its words are composed again"
    assert ask("DELIVERED", "zh")["result"]["ours"] == "+1.0%", "one result, whatever the language"
    known["result"], host.todays = None, {("facts", HASH): known}  # none has settled yet
    waits = [ask("DELIVERED", "en", NOW + timedelta(hours=n))["owed"] for n in (2, 2, 3, 4)]
    assert (waits, len(composed)) == ([False, False, True, True], 6), "composed again once due"
    assert ahead == [1, 2, 3, 4, 5, 6], "each day made anew is told once, for what is read ahead"
    assert sealed_books == ["sealed"] * 6, "its running book is opened once each time"


TODAYS_LISTS = r"""
const assert=require('node:assert/strict');const {chromium}=require('playwright-core');
(async()=>{
 const [launch,books]=process.argv.slice(1),sealed=Object.entries(JSON.parse(books));
 const browser=await chromium.launch({headless:true});
 const rows=(page,table,cell)=>page.locator(`[data-table="${table}"] tr[data-key]`).evaluateAll(
  (all,cell)=>Object.fromEntries(all.map(row=>
   [row.dataset.key.split(':')[1],row.querySelector(cell).textContent.trim()])),cell);
 try {
  const page=await browser.newPage();await page.goto(launch.replace(/#.*/,'')+'#page=overview');
  const failures=[];page.on('pageerror',error=>failures.push(error.message));
  const at=address=>page.goto(new URL('/workbench.html#'+new URLSearchParams(address),launch).href)
   .then(()=>page.reload());
  for (const [day,book] of sealed) {
   const of=shares=>Object.fromEntries(Object.entries(book).flatMap(shares));
   await at({page:'overview',date:day});
   await page.waitForFunction(day=>window.AlphaLattice.data.today().value?.date===day,day);
   const said=await page.evaluate(()=>window.AlphaLattice.data.today().value);
   assert.deepEqual([said.review,said.reviewed_as],['REVIEW_UNFINISHED',null]);
   // Its own pages stand at the same day: every holding at its weight, and every change of it.
   const place={page:'portfolio',book:said.book_task_id,performance:'forward',date:day,
    forward_update:said.earlier_update||''};
   await at(place);await page.waitForSelector('[data-table="held"] tr[data-key]');
   assert.deepEqual(await rows(page,'held','td.is-number'),
    of(([name,[,now]])=>now==='0.00%'?[]:[[name,now]]),day+': each holding at its own weight');
   await at({...place,list:'changes'});
   await page.waitForSelector('[data-table="moved"] tr[data-key]');
   const moved=await rows(page,'moved','td.is-figures');
   const side=(share,bare)=>share==='0.00%'?'\u2013':bare?share.replace('%',''):share;
   assert.deepEqual(moved,of(([name,[was,now]])=>name in moved||(was==='0.00%')!==(now==='0.00%')
    ?[[name,side(was,true)+' \u2192 '+side(now)]]:[]),
    day+': each share before and now is the one its own sealed update records');
   assert.ok(Object.keys(moved).length,day+': something changed');
   // A page of the same group keeps the day, and never shows another.
   await page.evaluate(()=>window.AlphaLattice.navigate('compare'));
   await page.waitForFunction(()=>window.AlphaLattice.data.raw()?.forward_holdings);
   const kept=await page.evaluate(()=>[window.AlphaLattice.data.today().value.date,
    window.AlphaLattice.data.raw().forward_holdings.entry_session]);
   assert.deepEqual(kept,[day,day],'the comparison stands at the same day');
  }
  assert.deepEqual(failures,[]);console.log('Each list tells its own day');
 } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
"""


@pytest.mark.proves("product_host.today_is_the_latest_delivered_day")
def test_todays_lists_tell_an_unreviewed_days_own_shares(tmp_path, monkeypatch):
    """A saved book run forward for three days, none reviewed: the latest day and an older one
    list what their own sealed updates hold, bought and sold, and the book's page stands at the
    same day with the shares before and now."""
    with activation_review_host(tmp_path / "workspace") as book:
        live, n = book.live, daily_inputs(book)
        service = SimpleNamespace(
            session=live,
            registry=live.operations.workspace_session.task_control_registry,
            get=partial(_json, live),
        )
        published, books = (), {}
        for day in range(3):
            value, _ = seed_update(
                service, n, previous=published[-1] if published else None, day=day
            )
            published = (*published, value)
            sealed = portfolio_update_positions(value, published)
            books[sealed.schedule.entry_session.isoformat()] = {
                name: [format_book_weight(was, precision=2), format_book_weight(now, precision=2)]
                for name, was, now in zip(
                    n.checkpoint.listing_labels, sealed.preceding, sealed.weights, strict=True
                )
                if was or now
            }
        days = sorted(books)
        history = _json(live, "/api/research-history")["entries"]
        assert {
            row["positions_session"] for row in history if row["kind"] == "CONTINUOUS_UPDATE"
        } == set(days)
        saved = str(n.checkpoint.book_task_id)
        own = _json(live, f"/api/workbench/today?book={saved}")
        assert (own["date"], own["days"], own["book_task_id"]) == (days[-1], days[::-1], saved)
        assert _json(live, f"/api/workbench/today?book={UUID(int=1)}")["status"] == "NO_BOOK"
        # The days are found in the history's one pass: no Task again, each plan and the one saved
        # checkpoint once.
        reads, asking = Counter(), get_ident()
        updates = live.operations.updates
        with monkeypatch.context() as patch:
            for owner, name in (
                (type(service.registry), "task"),
                (type(updates), "_plan_of"),
                (type(updates.store), "load_decision_checkpoint"),
            ):
                patch.setattr(owner, name, _counted(getattr(owner, name), reads, asking))
            live.operations.today(None, "en", str(UUID(int=1)))
        assert reads == Counter(_plan_of=3, load_decision_checkpoint=1)
        run_node(
            ["-e", TODAYS_LISTS, live.launch_url, json.dumps({d: books[d] for d in days[:0:-1]})],
            required=True,
            check=True,
            text=True,
            timeout=180,
            pinned_browser=True,
        )


@pytest.mark.proves("product_host.today_is_the_latest_delivered_day")
@pytest.mark.parametrize(
    ("query", "refused"),
    [
        ({"day": ["2026-12-14"]}, "workbench.query_field_unknown"),
        ({"date": ["yesterday"]}, "local_web.query_parameter_invalid:date"),
        ({"book": ["mine"]}, "local_web.query_parameter_invalid:book"),
        ({"update": ["mine"]}, "local_web.query_parameter_invalid:update"),
        ({"language": ["fr"]}, "local_web.query_parameter_invalid:language"),
    ],
    ids=["an unknown field", "no date", "no saved book", "no update", "an unknown language"],
)
def test_a_day_or_language_it_cannot_read_is_refused_by_name(query, refused):
    with pytest.raises(LocalWebError, match=refused):
        read_workbench_today(SimpleNamespace(), query)


_FRAMED = """
const assert=require('node:assert/strict'),{chromium}=require('playwright-core');
(async()=>{
 const [launch,foreign]=process.argv.slice(1),origin=new URL(launch).origin;
 const browser=await chromium.launch({headless:true});
 try {
  const context=await browser.newContext(),page=await context.newPage();
  const unsigned=await page.goto(origin+'/report/day');
  assert.equal(unsigned.status(),403);
  assert.ok((await page.content()).includes('local_web.session_token_absent'));
  await page.goto(launch);
  const inside=async url=>{await page.goto(url);
   const frame=await (await page.waitForSelector('iframe')).contentFrame();
   await frame.waitForLoadState();
   return frame.evaluate(()=>({said:document.querySelector('p')?.textContent||'',
    ran:document.documentElement.dataset.ran||'',
    styled:document.querySelector('p')?getComputedStyle(document.querySelector('p')).color:'',
    kept:document.querySelector('pre')?getComputedStyle(document.querySelector('pre')).whiteSpace
     :''})).catch(()=>null);};
  const read={said:'The day',ran:'',styled:'rgb(1, 2, 3)',kept:'pre-wrap'};
  assert.deepEqual(await inside(origin+'/workbench.html'),read);
  assert.notEqual((await inside(foreign+'/workbench.html'))?.said,'The day');
  await page.goto(origin+'/report/day');
  assert.equal(await page.evaluate(()=>document.documentElement.dataset.ran||''),'');
 } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
"""


@pytest.mark.proves("local_application.only_the_workbench_frames_a_days_report")
def test_a_days_report_shows_in_the_workbenchs_own_frame_alone():
    """A real browser: the signed-in Workbench frames the page with its own styles; a page of
    another origin is refused it, a browser without the session too, and a script in it never
    runs, framed or not."""
    page = (
        "<!doctype html><html><style>p{color:rgb(1,2,3)}</style><p>The day</p>"
        '<pre style="white-space:pre-wrap">A note</pre>'
        "<script>document.documentElement.dataset.ran='script'</script>"
        "<img src=/none.png onerror=\"document.documentElement.dataset.ran='handler'\"></html>"
    )

    def serving(address):
        web = LocalWebApplication()
        frame = f'<!doctype html><iframe src="{address}/report/day"></iframe>'
        web.add_asset("/workbench.html", frame.encode(), "text/html")

        @web.route("GET", "/report/day", session=True)
        def report(_query, _payload):
            return LocalWebResponse(
                HTTPStatus.OK,
                page.encode(),
                "text/html; charset=utf-8",
                content_security_policy=report_policy(page, framed=True),
                framed=True,
            )

        return LocalWebService(web, port=0)

    own = serving("")
    own.start()
    foreign = serving(own.url.rstrip("/"))
    foreign.start()
    try:
        run_node(
            ["-e", _FRAMED, own.launch_url, foreign.url.rstrip("/")],
            required=True,
            check=True,
            text=True,
            timeout=90,
            pinned_browser=True,
        )
    finally:
        foreign.stop()
        own.stop()
