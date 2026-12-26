"""What Record says of the days it names, by their updates."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID

import pytest

from alphalattice.control.product_host.composition import committee, workbench_history
from alphalattice.control.product_host.composition.research_history import ResearchHistory
from alphalattice.control.product_host.composition.workbench_history import (
    NAMED,
    read_workbench_history,
)
from alphalattice.interface.local_application.review_page import Stance
from alphalattice.interface.local_application.web import LocalWebError

TEST_SOURCE = "src/alphalattice/control/product_host/composition/workbench_history.py"
START = datetime(2026, 12, 14, 14, tzinfo=UTC)
BOOK = str(UUID(int=700))


def _day(number):
    return (START + timedelta(days=number)).date()


def _published(
    day,
    *,
    before=(0.5, 0.5, 0.0, 0.0),
    after=(0.5, 0.0, 0.5, 0.0),
    parent=None,
    settles=(),
    ends=None,
    checkpoint="checkpoint",
):
    """An update's last publication: the weights it goes from and to, the publication before it,
    the day its holdings end (the next, where not said) and the days whose holdings it settled,
    each at its day number in basis points."""
    proposal = SimpleNamespace(
        content_hash=f"proposal {day}",
        schedule=SimpleNamespace(
            entry_session=_day(day),
            holding_end_session=_day(ends or day + 1),
        ),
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
        observed_through=_day(day),
        pending_proposal=proposal,
        events=[*events, entered],
    )


class _nothing_held:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None


def _host(*, reads=None, broken=(), published=None, listed=()):
    """A Host that holds the updates a test names by their numbers. It counts each record it opens
    in `reads`; `published` holds what each day's update published, a plain one where it names
    none; `listed` the reviews the workspace published, the newest first, each with its update; a
    record in `broken`, or what follows a publication named there, cannot be read."""
    reads = [] if reads is None else reads

    def checkpoint(name):
        if name in broken:
            raise ValueError("portfolio.checkpoint_invalid")
        return SimpleNamespace(
            book_task_id=UUID(BOOK), listing_labels=tuple(f"T{n}" for n in range(4))
        )

    def task(task_id):
        if task_id in broken:
            raise KeyError(task_id)
        return task_id

    def opened(name):
        """An update's last publication, or why it cannot be read."""
        if name.int in broken:
            raise ValueError("store.torn")
        plain = _published(name.int, checkpoint=f"checkpoint {name.int}")
        return (published or {}).get(name.int) or plain

    def successor(checkpoint, parent):
        """The publication after one of this book, or None where it is the last."""
        reads.append(("after", parent))
        if parent in broken:
            raise ValueError("store.torn")
        after = [p for p in (published or {}).values() if p.parent_hash == parent]
        return next((p for p in after if p.checkpoint_hash == checkpoint), None)

    def plan_of(task, current):
        return SimpleNamespace(checkpoint_hash="checkpoint", update=task)

    updates = SimpleNamespace(
        _plan_of=plan_of,
        _need=lambda plan, _stage: SimpleNamespace(products=[plan.update]),
        _load=lambda _kind, name, _of: opened(name),
        store=SimpleNamespace(decision_successor=successor),
    )

    def listing(*, kind, limit):
        assert (kind, limit) == ("CRO_REVIEW", None), "each day's own is among them all"
        books = [(of and {"update_task_id": str(UUID(int=of))}, name) for of, name in listed]
        return {"entries": [{"book": b, "review_publication_hash": n} for b, n in books]}

    def review(name):
        reads.append(("review", name))
        if name in broken:
            raise ValueError("cro_review.publication_tampered")
        of = UUID(int=int(name.split()[1]))
        subject = SimpleNamespace(update_task_id=of, update_publication_hash=f"published {of.int}")
        dossier = SimpleNamespace(
            update_subject=subject,
            model_dump=lambda **_: {
                "coverage": {"unreached_ending_weight_coverage": 0.0},
                "issuers": [{"entity_id": f"company {n}", "tickers": [f"T{n}"]} for n in range(3)],
            },
        )
        severities = ["MODERATE", "LOW", "LOW"][: of.int]  # only the first of its risks is serious
        issues = [
            {"issue_handle": f"I{n}", "affected_entities": [f"company {n}"], "severity_if_true": s}
            for n, s in enumerate(severities)
        ]
        receipt = {"submission": {"material_issues": issues}}
        return SimpleNamespace(
            dossier=dossier,
            recommendation=SimpleNamespace(model_dump=lambda **_: {"route": "PROCEED"}),
            receipt=SimpleNamespace(model_dump=lambda **_: receipt),
        )

    history = SimpleNamespace(
        research_updates=lambda: updates,
        updates=lambda: updates,
        final_publication=ResearchHistory.final_publication,
        checkpoint=checkpoint,
        listing=listing,
    )
    return SimpleNamespace(
        dispatcher=SimpleNamespace(serving_request=_nothing_held, clock=lambda: START),
        goals=SimpleNamespace(store=None),
        workspace_session=SimpleNamespace(task_control_registry=SimpleNamespace(task=task)),
        review=SimpleNamespace(review_publications=SimpleNamespace(read=review)),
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


def _read(host, *numbers):
    """What the days of these updates came to, by their numbers."""
    answer = read_workbench_history(host, {"day": [str(UUID(int=n)) for n in numbers]})
    assert answer["status"] == "DAYS"
    return {UUID(update).int: said for update, said in answer["days"].items()}


@pytest.mark.proves("product_host.history_says_what_each_request_gave")
def test_a_day_says_its_book_and_what_it_changed():
    changed = _published(2, before=(0.5, 0.5, 0.0, 0.0), after=(0.4, 0.0, 0.3, 0.3))
    said = _read(_host(published={2: changed}), 2)[2]
    counts = {"held": 3, "before": 2, "net": 1}
    counts |= {"opened": 2, "increased": 0, "reduced": 1, "exited": 1}
    assert said == {
        "day": "2026-12-16",
        "update": str(UUID(int=2)),
        "book": BOOK,
        "counts": counts,
        "net": None,
        "verdict": None,
        "watched": 0,
        "waits": None,
        "unreadable": None,
    }


@pytest.mark.proves("product_host.history_says_what_a_days_holdings_came_to")
def test_a_day_says_the_result_a_later_update_settled_of_its_own_proposal(cost):
    """At its book's own cost, whether the next day settled it or a day nobody named between the
    two; a day not settled yet, and one whose settlement belongs to another proposal, says none."""
    published = {
        5: _published(5, parent="published 4", settles=(40,)),
        4: _published(4, parent="published 33"),
        33: _published(33, parent="published 32", settles=(2,)),
        32: _published(32, parent="published 2", settles=(1,)),
        2: _published(2, parent="published 1", ends=33),
        1: _published(1, parent="published 0", ends=32),
    }
    reads = []
    days = _read(_host(published=published, reads=reads), 5, 4, 2, 1)
    assert {day: said["net"] for day, said in days.items()} == {
        5: None,
        4: None,
        2: 0.0002,
        1: 0.0001,
    }
    walked = {name for kind, name in reads if kind == "after"}
    assert walked == {"published 5", "published 2", "published 32"}, "only where a day's own ends"
    assert cost == [BOOK], "a book's cost is read once"


@pytest.fixture
def floors(monkeypatch):
    """What each day's committee said, by its update: whether any holding is objected to and what
    it decided, None while it has not; a day that named none had no committee."""
    said = {}

    def published_floor(_store, task, publication):
        assert publication == f"published {UUID(task).int}", "the floor of that very publication"
        return said.get(UUID(task).int)

    monkeypatch.setattr(committee, "published_floor", published_floor)
    monkeypatch.setattr(committee, "verdict", lambda floor, _now: floor and floor["decided"])
    monkeypatch.setattr(committee, "stances_on_holdings", lambda floor: floor["stances"])
    return said


@pytest.mark.proves("product_host.history_says_how_each_day_was_reviewed")
def test_a_day_says_the_word_of_the_review_published_last_of_it(floors):
    """The review's own word, with its slots, and how many companies it says to watch, by a serious
    risk or by a member's objection; a committee that has not decided is said instead."""
    against = {f"T{n}": [Stance("PM", "OBJECT")] for n in (1, 9)}
    floors[2] = {"decided": {"outcome": "DECLINE"}, "stances": against}
    floors[3] = {"decided": None, "stances": {}}
    listed = [
        (3, "review 3"),
        (2, "review 2"),
        (None, "review 9"),
        (1, "review 1"),
        (2, "review 7"),
    ]
    reads = []
    days = _read(_host(listed=listed, reads=reads), 4, 3, 2, 1)
    assert [(said["verdict"], said["waits"], said["watched"]) for said in days.values()] == [
        (None, None, 0),
        (None, "COMMITTEE_OPEN", 0),
        ({"word": "declined_disputed", "slots": {"count": 2}, "tone": "bad"}, None, 3),
        ({"word": "review_passed", "slots": {}, "tone": "good"}, None, 1),
    ]
    assert [name for kind, name in reads if kind == "review"] == [
        "review 3",
        "review 2",
        "review 1",
    ]


@pytest.mark.proves("product_host.history_says_how_each_day_was_reviewed")
def test_a_review_that_cannot_be_read_or_is_of_another_day_leaves_the_day_standing(floors):
    listed = [(3, "review 1"), (2, "review 2"), (1, "review 1")]
    days = _read(_host(listed=listed, broken={"review 2"}), 3, 2, 1).values()
    assert [str(said["unreadable"]).partition(":")[0] for said in days] == [
        "research_history.entry_unreadable",
        "cro_review.publication_tampered",
        "None",
    ]
    assert [bool(said["verdict"]) for said in days] == [False, False, True]
    assert [said["counts"]["opened"] for said in days] == [1, 1, 1], "what each day did stands"


@pytest.mark.proves("product_host.history_names_a_record_it_cannot_read")
def test_a_day_whose_record_cannot_be_read_says_so_and_hides_no_other():
    """A lost Task, a publication that fails its own proof, a book's record and what followed a
    day: each says why, with what was read; no book is guessed, and one named twice is said once."""
    published = {2: _published(2, parent="published 1"), 1: _published(1)}
    host = _host(published=published, broken={UUID(int=5), 4, "published 2"})
    days = _read(host, 5, 4, 3, 2, 1, 2)
    codes = {day: said["unreadable"] for day, said in days.items()}
    assert codes.pop(5).startswith("research_history.entry_unreadable")
    assert codes == {4: "store.torn", 3: None, 2: "store.torn", 1: None}
    assert [day for day, said in days.items() if said["day"] is None] == [5, 4]
    assert days[2]["counts"]["opened"] == 1, "what the day did is its own record's to say"
    lost = _read(_host(published=published, broken={"checkpoint"}), 1)[1]
    assert lost["unreadable"] == "portfolio.checkpoint_invalid"
    assert (lost["book"], lost["counts"]["opened"]) == (None, 1)


@pytest.mark.proves("product_host.history_names_a_record_it_cannot_read")
@pytest.mark.parametrize(
    ("query", "code"),
    [
        ({}, "workbench.query_field_unknown"),
        ({"day": ["2026-12-14"]}, "local_web.query_parameter_invalid:day"),
        (
            {"day": [str(UUID(int=n)) for n in range(NAMED + 1)]},
            "local_web.query_parameter_invalid:day",
        ),
        ({"day": [str(UUID(int=1))], "language": ["en"]}, "workbench.query_field_unknown"),
    ],
    ids=["no day", "no update", "more than a page", "a language"],
)
def test_a_question_it_does_not_know_is_refused_by_name(query, code):
    with pytest.raises(LocalWebError, match=code):
        read_workbench_history(_host(), query)
