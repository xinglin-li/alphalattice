"""The limits the owner of the money sets: what a person is asked, and what their yes writes."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any, cast

import pytest

from alphalattice.control.product_host.limits import owner_limits
from alphalattice.control.product_host.limits.owner_limits import bound_now, day_rules
from alphalattice.foundation.data_layer.owner_limits import OwnerLimits
from alphalattice.interface.local_application import web
from tests._support.asked_persons import Agent, click
from tests._support.portfolio_book_fixtures import entry_book_without_paper
from tests.portfolio_strategy_lab.host_requests import _json

TEST_SOURCE = "src/alphalattice/control/product_host/limits/owner_limits.py"
ROADS = ["page", "conversation"]


@pytest.fixture(autouse=True)
def _a_page_stays_open(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(web, "PAGE_QUIET_SECONDS", float("inf"))


def _set(agent: Agent, said: dict[str, Any] | None = None, **limits: Any) -> dict[str, Any]:
    return agent.send(said, operation="STRATEGY_LIMITS_SET", **limits)


def _asked(answer: dict[str, Any]) -> dict[str, Any]:
    assert "person_questions" in answer, answer
    [question] = answer["person_questions"]
    return dict(question)


def _yes(live: Any, agent: Agent, question: dict[str, Any], road: str, **sent: Any) -> Any:
    """The person's yes to a question, on the page or in their words to the agent that asked."""
    if road == "page":
        return click(live, question, "approve")
    said = {"question": None, "words": "Yes.", "question_id": question["question_id"]}
    return _set(agent, said, **sent)


def _stands(live: Any) -> dict[str, Any]:
    """What the page shows: each limit that is set."""
    rows = _json(live, "/api/strategy/limits")["limits"]
    assert len(rows) == 4
    return {row["limit"]: row["value"] for row in rows if row["value"] is not None}


@pytest.mark.proves("product_host.a_limit_is_set_by_its_owners_yes")
@pytest.mark.parametrize("road", ROADS, ids=ROADS)
def test_a_first_limit_is_asked_in_its_own_words_and_set_by_the_yes(live: Any, road: str) -> None:
    """Nothing stands before the yes, and after it the page says when and by which road."""
    agent = Agent(live)
    question = _asked(_set(agent, largest_name=0.1, traded_a_day=0.25004))
    for fact in ("One company, at most: 10% (now not set)", "25.004%", "one strategy's own book"):
        assert fact in question["words"], question["words"]
    assert "未设置" in question["words_zh"]
    assert _stands(live) == {}
    _yes(live, agent, question, road, largest_name=0.1, traded_a_day=0.25004)
    assert _stands(live) == {"largest_name": 0.1, "traded_a_day": 0.25004}
    [row] = [
        row
        for row in _json(live, "/api/strategy/limits")["limits"]
        if row["limit"] == "largest_name"
    ]
    who = "workbench" if road == "page" else agent.provenance.vendor
    assert (row["last_change"]["by"], row["last_change"]["who"]) == ("person", who)


@pytest.fixture
def limited(live: Any) -> Agent:
    """An agent of a Host whose person has said yes to a tenth in one name."""
    agent = Agent(live)
    click(live, _asked(_set(agent, largest_name=0.1)), "approve")
    assert _stands(live) == {"largest_name": 0.1}
    return agent


@pytest.mark.proves("product_host.a_limit_is_set_by_its_owners_yes")
def test_an_agent_makes_a_limit_narrower_alone_and_asks_to_widen_or_remove(
    live: Any, limited: Agent
) -> None:
    narrower = _set(limited, largest_name=0.08)
    assert narrower["status"] == "LIMITS_SET" and _stands(live) == {"largest_name": 0.08}
    [last] = [row["last_change"] for row in narrower["limits"] if "last_change" in row]
    assert (last["by"], last["who"], last["was"]) == ("agent", limited.provenance.vendor, 0.1)
    assert _set(limited, largest_name=0.08)["status"] == "UNCHANGED"
    for wanted in ({"largest_name": 0.09}, {"limit_removed": "largest_name"}):
        asked = _set(limited, **wanted)
        assert asked["status"] == "PERSON_DECISION_REQUIRED"
        assert click(live, _asked(asked), "decline")["status"] == "DECISION_ANSWERED"
    assert _stands(live) == {"largest_name": 0.08}


@pytest.mark.proves("product_host.a_limit_is_set_by_its_owners_yes")
@pytest.mark.parametrize("road", ROADS, ids=ROADS)
def test_a_yes_to_limits_that_moved_since_is_asked_again(
    live: Any, limited: Agent, road: str
) -> None:
    """The question named what stood; another change came before the yes to it."""
    question = _asked(_set(limited, largest_name=0.3))
    _set(limited, largest_name=0.05)
    late = _yes(live, limited, question, road, largest_name=0.3)
    assert late["failure_code"] == "owner_limits.changed_since", late
    assert _stands(live) == {"largest_name": 0.05}


@pytest.mark.proves("product_host.a_limit_is_set_by_its_owners_yes")
@pytest.mark.parametrize(
    ("sent", "code"),
    [
        ({}, "owner_limits.one_request"),
        ({"largest_name": 0.1, "limit_removed": "largest_name"}, "owner_limits.one_request"),
        ({"largest_name": 0.1, "limit_opens": "pair"}, "owner_limits.one_request"),
        ({"largest_name": 10.0}, "owner_limits.value"),
        ({"limit_opens": "pair"}, "owner_limits.not_stopped"),
    ],
    ids=["nothing", "set-and-removed", "set-and-opened", "ten-times-the-book", "buys-already"],
)
def test_a_request_that_says_no_one_thing_is_refused_by_name(
    live: Any, sent: dict[str, Any], code: str
) -> None:
    assert _set(Agent(live), **sent)["failure_code"] == code
    assert _stands(live) == {}


def _fallen(monkeypatch: pytest.MonkeyPatch, live: Any, *returns: float) -> None:
    """One strategy at work whose settled days came to these."""
    first = date(2026, 9, 1)
    days = [first + timedelta(days=at) for at in range(len(returns) + 1)]
    events = [
        SimpleNamespace(
            entry=SimpleNamespace(
                schedule=SimpleNamespace(entry_session=day, holding_end_session=ended)
            ),
            net_return_5bps=earned,
        )
        for day, ended, earned in zip(days, days[1:], returns, strict=False)
    ]
    history = (SimpleNamespace(events=events, pending_proposal=None),)
    running = SimpleNamespace(
        history_hash="h", name="Two factors", initial_book=entry_book_without_paper(first)
    )
    updates = SimpleNamespace(running=lambda _name, current: running, history=lambda _hash: history)
    monkeypatch.setattr(live.operations, "activations", SimpleNamespace(running=lambda: ("pair",)))
    monkeypatch.setattr(type(live.operations), "updates", updates)


@pytest.mark.proves("product_host.a_limit_is_set_by_its_owners_yes")
@pytest.mark.parametrize("road", ROADS, ids=ROADS)
def test_a_strategy_that_fell_buys_again_on_a_yes_that_names_its_fall(
    live: Any, limited: Agent, road: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The highest value begins anew from the day of the yes, so a second fall asks once more."""
    _fallen(monkeypatch, live, 0.1, -0.3)
    with monkeypatch.context() as unread:  # with no limit on a fall, no book is opened for one
        unread.setattr(type(live.operations), "updates", SimpleNamespace())
        assert _json(live, "/api/strategy/limits")["stopped"] == []
    click(live, _asked(_set(limited, deepest_fall=0.2)), "approve")
    [stopped] = _json(live, "/api/strategy/limits")["stopped"]
    assert (stopped["name"], stopped["since"]) == ("Two factors", "2026-09-02")
    earlier = _asked(_set(limited, limit_opens="pair"))
    _set(limited, deepest_fall=0.15)  # what the first question named has moved
    late = _yes(live, limited, earlier, road, limit_opens="pair")
    assert late["failure_code"] == "owner_limits.changed_since", late
    question = _asked(_set(limited, limit_opens="pair"))
    for fact in ("Two factors", "30%", "2026-09-02", "15%"):
        assert fact in question["words"], question["words"]
    under_way = bound_now("pair")  # what a day planned before the yes is held to after it
    _yes(live, limited, question, road, limit_opens="pair")
    assert _json(live, "/api/strategy/limits")["stopped"] == []
    held: Any = (live.operations.updates.history("h"), SimpleNamespace(events=()), date(2026, 9, 4))
    book: Any = SimpleNamespace(strategy="pair", ordered_listing_ids=())
    days = [
        day_rules(live.operations, bound, book, *held) for bound in (under_way, bound_now("pair"))
    ]
    assert [day is not None and day.fall is not None for day in days] == [True, False]
    assert _set(limited, limit_opens="pair")["failure_code"] == "owner_limits.not_stopped"

    _fallen(monkeypatch, live, 0.1, -0.3, 0.05, -0.25)
    [again] = _json(live, "/api/strategy/limits")["stopped"]
    assert (again["since"], round(again["fall"], 9)) == ("2026-09-04", 0.25)


@pytest.mark.proves("product_host.a_limit_is_set_by_its_owners_yes")
def test_a_sector_limit_counts_a_book_by_its_own_strategys_sectors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The strategy was trained with two of its names in one sector, which the workspace says of
    others now. They are counted as the strategy has them, a name it does not hold as last said."""
    now = {"a": "Energy", "b": "Utilities", "new": "Energy"}
    known = SimpleNamespace(at=lambda _day: now)
    monkeypatch.setattr(owner_limits, "sectors_over", lambda *_, **__: known)
    trained = {"a": "Technology", "b": "Technology", "left": "Energy"}
    monkeypatch.setattr(owner_limits, "trained_sectors", lambda *_: trained)
    market: Any = SimpleNamespace(database=SimpleNamespace(workspace=None))
    running: Any = SimpleNamespace(ordered_listing_ids=("a", "b", "new", "nobody-knows"))
    bound = owner_limits.Bound(OwnerLimits(largest_sector=0.3))

    rules = day_rules(market, bound, running, (), cast(Any, SimpleNamespace(events=())), date.max)

    assert rules is not None
    assert rules.sectors == {"a": "Technology", "b": "Technology", "new": "Energy"}
