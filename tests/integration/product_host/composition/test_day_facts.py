"""The result since the first day held, ours against the S&P 500's over the same days."""

import os
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID, uuid4

import numpy as np
import pytest

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.capabilities.portfolio_inputs.benchmark import build_portfolio_benchmark_surface
from alphalattice.control.product_host.composition import (
    day_facts,
    portfolio_result_context,
)
from alphalattice.control.product_host.composition.day_facts import (
    result_beside_index,
    why_no_positions,
)
from alphalattice.control.product_host.verdicts import index_days
from alphalattice.control.product_host.verdicts.index_days import (
    index_beside_judged,
    index_returns,
    index_sessions,
    replayed_days,
)
from alphalattice.control.task_control.file_list import read_list
from alphalattice.foundation.data_layer.calls import tracking_price_reads
from alphalattice.foundation.feature_engine.runtime.strategy_days import ListThen
from alphalattice.foundation.feature_engine.storage.repositories import FeatureStateRepository
from alphalattice.foundation.market_data_ops.storage import duckdb as market_store
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.investment.portfolio_strategy_lab.application import strategy_trial
from alphalattice.investment.portfolio_strategy_lab.application.file_book import (
    PortfolioFileCheckpoint,
)
from alphalattice.markets import market
from alphalattice.protocols.plugin_contract.readers import NotHeld
from tests.portfolio_strategy_lab.local_web_support import admit_market_fixture

TEST_SOURCE = "src/alphalattice/control/product_host/composition/day_facts.py"


@pytest.fixture
def told(qualified):
    """The workspace once a Host opened it, which told on what basis its prices come."""
    admit_market_fixture(qualified, "data-update-qa")
    return qualified


def _index_opens(workspace):
    """The index fund's own last stored opens by session: what a reader checks the page with."""
    market = MarketDataRepository(workspace)
    reference = FeatureStateRepository(workspace, market_data=market).market_reference("SPY")
    listing = reference["listing_id"]
    bars = market.raw_bar_tables({listing: None})[listing].to_pylist()[-5:]
    assert not [a for a in market.actions(listing) if a.effective_date >= bars[0]["session_date"]]
    return {bar["session_date"]: bar["open"] for bar in bars}


def _settled(sessions, returns):
    """Settled days as an update's record lists them: each opens where the one before ended."""
    days = zip(sessions, sessions[1:], sessions[2:], returns, strict=False)
    return [
        {
            "formation_session": formed.isoformat(),
            "entry_session": entered.isoformat(),
            "holding_end_session": ended.isoformat(),
            "net_simple_return": ours,
        }
        for formed, entered, ended, ours in days
    ]


@pytest.mark.proves("product_host.a_day_says_its_result_against_the_index")
def test_our_result_stands_against_the_index_over_the_same_settled_days(told):
    """Both start at the first open held and are compounded to the last open settled, each day's
    under the day it was held, as Record names it. A day the index holds no closing open for
    counts for neither."""
    opens = _index_opens(told)
    days = list(opens)
    unpriced = days[-1] + timedelta(days=40)
    settled = _settled([*days, unpriced], (0.01, -0.02, 0.03, 0.5))
    said = result_beside_index(settled, index_returns(told, settled))
    index = [opens[day] / opens[days[1]] - 1 for day in days[1:]]
    ours = [0.0, 0.01, 1.01 * 0.98 - 1, 1.01 * 0.98 * 1.03 - 1]
    assert [point["date"] for point in said["line"]] == [day.isoformat() for day in days[:-1]]
    assert [point["index"] for point in said["line"]] == pytest.approx(index, abs=1e-6)
    assert [point["ours"] for point in said["line"]] == pytest.approx(ours, abs=1e-6)


@pytest.mark.proves("product_host.a_day_says_its_result_against_the_index")
def test_a_judged_span_has_the_index_on_each_day_it_has_a_price_for(told):
    """A day it was judged on is held from the next open to the one after, as an update's is. One
    with no open after it takes no other with it."""
    held = index_sessions(told)
    formed = [day.isoformat() for day in held[-12:]]
    judged, too_late = (
        {"daily": {"sessions": of, "strategy": [0.0] * len(of)}} for of in (formed[:10], formed)
    )
    index = index_returns(told, _settled(held[-12:], [0.0] * 10))
    assert index_beside_judged(told, judged) == index
    assert index_beside_judged(told, too_late) == index  # no open stands after its last two


@pytest.mark.proves("product_host.todays_first_read_loads_only_what_it_shows")
def test_the_index_is_read_from_its_own_prices_alone(told, monkeypatch):
    """A page asks one fund's prices and no more: no feature input, whose read loads the
    catalogue, no manifest of every company, and no evidence hashed. Its figures are the sealed
    benchmark's own, to the bit."""
    sessions = index_days.index_sessions(told)[-12:]
    settled = _settled(sessions, [0.0] * 10)
    sealed = build_portfolio_benchmark_surface(workspace=told, formation_sessions=sessions[:10])
    asked = []
    for owner, name in (
        (FeatureStateRepository, "feature_source_inputs"),
        (MarketDataRepository, "current_quality_filtered_research_manifest"),
        (market_store, "identity_blake3"),
    ):
        real = getattr(owner, name)
        monkeypatch.setattr(
            owner, name, lambda *a, _r=real, _n=name, **k: asked.append(_n) or _r(*a, **k)
        )
    with tracking_price_reads() as reads:
        index = index_returns(told, settled)
    assert reads.days == (sessions[1], sessions[-1])
    assert list(index.values()) == list(sealed.simple_returns)
    assert list(index) == [day.isoformat() for day in sessions[:10]]
    assert asked == []

    # A strategy file's benchmark actually reads the named list's bars, including the
    # preceding month used to initialize the equal-weight holding.
    store = MarketDataRepository(told)
    listing = FeatureStateRepository(told, market_data=store).market_reference("SPY")["listing_id"]
    own = read_list("names: SPY")
    assert own is not None
    monkeypatch.setattr(
        strategy_trial,
        "named_list",
        lambda _workspace, _of, days, **_known: SimpleNamespace(
            members=dict.fromkeys(days, (listing,))
        ),
    )
    month_before = (sessions[0].replace(day=1) - timedelta(days=1)).replace(day=1)
    held = store.raw_bar_tables({listing: month_before}, through=sessions[-1])[listing]
    actual = held.column("session_date")
    with tracking_price_reads() as reads:
        beside = day_facts.held_list_returns(told, own, settled, {"records": []})
    assert set(beside) == set(index)
    assert reads.days == (actual[0].as_py(), actual[-1].as_py())


@pytest.mark.proves("product_host.todays_first_read_loads_only_what_it_shows")
def test_a_days_rows_load_no_study_runner():
    """The rows of a day come from a module that saved books share; the runner of new studies,
    half a second of imports, loads with the one read that asks it."""
    owner = "alphalattice.control.product_host"
    probe = (
        f"import sys, {owner}.composition.portfolio_result_context, {owner}.composition.day_facts; "
        f"print('{owner}.research_authoring.execution' in sys.modules)"
    )
    said = spawn.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[4] / "src")},
        check=True,
    )
    assert said.stdout.strip() == "False"


@pytest.mark.proves("product_host.a_day_says_its_result_against_the_index")
def test_a_first_day_has_no_result_and_asks_for_no_price(tmp_path):
    assert index_returns(tmp_path / "no workspace", []) == {}
    assert result_beside_index([], {}) is None


def _operations(cost, tmp_path):
    """One saved book, run at a cost a side."""
    ledger = SimpleNamespace(
        load_result=lambda name: SimpleNamespace(economic_ledger_hash=f"{name} economics"),
        load_economics={"result economics": SimpleNamespace(cost_bps_per_side=cost)}.get,
    )
    manifests = {UUID(int=7): SimpleNamespace(result_hash="result", program_hash="program")}
    return SimpleNamespace(
        application=SimpleNamespace(
            ledger=ledger, pipeline=SimpleNamespace(find_for_task=manifests.get)
        ),
        workspace_session=SimpleNamespace(workspace=tmp_path),
    )


@pytest.mark.proves("product_host.a_day_says_its_result_against_the_index")
@pytest.mark.parametrize(
    ("cost", "said"), [("5", 0.02), ("10.0", 0.01), ("7.5", None)], ids=["5", "10", "not kept"]
)
def test_a_days_result_is_read_at_its_own_books_cost(monkeypatch, tmp_path, cost, said):
    """The record keeps two costs a side; a book run at another has no result to show."""
    lanes = {"5": {"series": [0.02]}, "10": {"series": [0.01]}}
    performance = {"source_book_task_id": str(UUID(int=7)), "cost_lanes": lanes}
    monkeypatch.setattr(day_facts, "index_returns", lambda *_: "the index")
    monkeypatch.setattr(day_facts, "result_beside_index", lambda days, index: (days[0], index))
    answer = day_facts.day_result(_operations(cost, tmp_path), performance)
    assert answer == (None if said is None else (said, "the index"))


def _ends(session):
    """The end of a holding: the session it ends on, and that session's open."""
    return {"holding_end_session": session, "holding_end_open_at": f"{session}T14:30:00+00:00"}


HELD = {"active_entry": None, "pending_proposal": None, "checkpoint_hash": "book"}
"""A publication that proposes nothing and entered nothing."""


def _published(own, entered=None, *, own_in_time=True, entered_in_time=True):
    """An update by the ends of two holdings, its own and the one entered before, each published
    before it was entered or not."""

    def one(proposal, in_time):
        claim = (
            "TIMELY_RESEARCH_NOT_TRADE_ADVICE" if in_time else "POST_OBSERVED_QA_NOT_TIMELY_ADVICE"
        )
        return {"claim": claim, "pending_proposal": {"content_hash": proposal}}

    settled = None
    if entered is not None:
        settled = {"proposal_hash": "entered", "entry": {"schedule": _ends(entered)}}
    return {
        "schedule": _ends(own),
        "publication": {"active_entry": settled, **one("own", own_in_time)},
        "history": [one("entered", entered_in_time), one("own", own_in_time)],
    }


@pytest.mark.proves("product_host.a_day_says_its_result_against_the_index")
@pytest.mark.parametrize(
    ("update", "day"),
    [
        (_published("2026-12-24"), 24),
        (_published("2026-12-24", "2026-12-23"), 23),
        (_published("2026-12-29", "2026-12-28", entered_in_time=False), 29),
        (_published("2026-12-30", "2026-12-29", entered_in_time=False), 30),
        (_published("2026-12-29", "2026-12-28", own_in_time=False, entered_in_time=False), 30),
        (_published("2026-12-24", own_in_time=False), 28),
    ],
    ids=[
        "its own",
        "entered before",
        "a weekend",
        "an evening",
        "an open market",
        "over a holiday",
    ],
)
def test_the_first_result_is_of_the_first_holding_published_before_it_was_entered(update, day):
    """One worked out afterwards counts as no result (`_realized_performance`), so its end is
    promised to nobody. The day is due once its prices are in, two hours after a whole session's
    close."""
    due = datetime(2026, 12, day, 23, tzinfo=UTC)
    assert day_facts.first_result(update) == (f"2026-12-{day}", due)


@pytest.mark.proves("product_host.a_day_says_its_result_against_the_index")
def test_the_next_sessions_prices_are_in_by_its_own_clock():
    """New York's clocks go back between these two sessions, so the second opens an hour later."""
    late = _published("2026-10-30", own_in_time=False)
    late["schedule"]["holding_end_open_at"] = "2026-10-30T13:30:00+00:00"
    due = datetime(2026, 11, 2, 23, tzinfo=UTC)
    assert day_facts.first_result(late) == ("2026-11-02", due)


@pytest.mark.proves("product_host.a_day_says_its_result_against_the_index")
def test_a_replays_last_two_sessions_have_not_ended():
    """Each session's holding opens at the next one and ends at the one after."""
    sessions = [date(2026, 12, day) for day in (17, 18, 21, 22)]
    rows = [{"session": day.isoformat(), "net_simple_return": 0.01} for day in sessions]
    assert replayed_days(rows, sessions[-1]) == _settled(sessions, (0.01, 0.01))
    assert replayed_days(rows, None) == replayed_days([], sessions[-1]) == []


@pytest.mark.proves("product_host.a_day_says_its_result_against_the_index")
def test_an_update_of_no_saved_book_has_no_result(tmp_path):
    """A day is still told when its first result comes."""
    settled = {"5": {"series": [{"net_simple_return": 0.01}]}}
    readback = {
        "realized_performance": {"source_book_task_id": None, "cost_lanes": settled},
        "schedule": {"formation_session": "2026-12-22", **_ends("2026-12-24")},
        "publication": {**HELD, "claim": "TIMELY_RESEARCH_NOT_TRADE_ADVICE"},
        "history": [],
        "listing_labels": {},
    }
    running = SimpleNamespace(book_task_id=None)
    said = day_facts.day_facts(_operations("5", tmp_path), readback, [], running)
    none = {"sectors": {}, "listed": {}, "chosen": {}, "put_off": [], "labels": {}}
    none |= {"limits": None, "limits_entered": None, "list": None}
    due = {"first": "2026-12-24", "due": datetime(2026, 12, 24, 23, tzinfo=UTC)}
    assert said == {"result": None, "picked": "2026-12-22"} | due | none


@pytest.mark.proves("product_host.a_day_says_its_result_against_the_index")
def test_a_stopping_files_day_keeps_its_result_and_the_industries_it_was_told(
    monkeypatch, tmp_path
):
    """It proposes nothing more: its result is read at the judge's cost, and its industries as
    they were told for the answer that set its holdings, sealed by the update before."""
    monkeypatch.setattr(day_facts, "index_returns", lambda *_: "the index")
    monkeypatch.setattr(day_facts, "result_beside_index", lambda days, _index: days)
    monkeypatch.setattr(
        *(day_facts, "list_then"),
        lambda _workspace, day, *, now_us, of: ListThen(("b", "c"), now_us * 10),
    )
    monkeypatch.setattr(
        *(day_facts, "industries"),
        lambda _workspace, day, names, *, known_us: (
            dict.fromkeys(names) | {"a": f"{day} at {known_us}", "b": "Energy"}
        ),
    )

    def asked(day, known_us):
        schedule = {"formation_session": f"2026-12-{day}"}
        decided = {"schedule": schedule, "input": {"known_us": known_us}, "content_hash": str(day)}
        return {"claim": "TIMELY_RESEARCH_NOT_TRADE_ADVICE", "pending_proposal": decided}

    readback = {
        "realized_performance": {
            "source_book_task_id": None,
            "cost_lanes": {"5": {"series": ["settled"]}},
        },
        "schedule": {"formation_session": "2026-12-22", **_ends("2026-12-24")},
        "publication": {**HELD, "claim": "TIMELY_RESEARCH_NOT_TRADE_ADVICE"},
        "history": [asked(21, 1), asked(22, 2), HELD | {"claim": "POST_OBSERVED"}],
        "position_rows": [{"listing_id": "a", "name": "AAA"}],
        "listing_labels": {"a": "AAA"},
    }
    running = Mock(spec=PortfolioFileCheckpoint, universe="us-current-index-research")
    said = day_facts.day_facts(_operations("5", tmp_path), readback, [], running)
    assert day_facts.settled_days(_operations("5", tmp_path), readback, running) == ["settled"]
    assert said["result"] == ["settled"] and said["chosen"] == {}
    assert said["sectors"] == {"AAA": "2026-12-22 at 20"}, "held, and on the list no more"
    assert said["listed"] == {"Energy": 50.0, "": 50.0}, "the list alone"


@pytest.mark.proves("product_host.a_day_says_its_result_against_the_index")
def test_a_workspace_without_a_price_store_has_no_index(tmp_path):
    """Nothing is made there either: a page that only reads leaves the folder as it was."""
    settled = {
        "formation_session": "2026-12-14",
        "entry_session": "2026-12-15",
        "holding_end_session": "2026-12-16",
    }
    assert index_days.index_sessions(tmp_path) == ()
    assert index_days.index_returns(tmp_path, [settled]) == {}
    assert list(tmp_path.iterdir()) == []


@pytest.mark.proves("product_host.a_days_holdings_stand_beside_the_whole_list")
def test_each_industry_says_its_part_of_the_list_the_book_chooses_from(monkeypatch, tmp_path):
    """The list is the book's own on the session its weights were formed, by its companies, those
    of no industry on record among them."""
    known = {"a": "Energy", "b": "Technology", "c": "Technology", "d": ""}
    asked = []
    monkeypatch.setattr(
        portfolio_result_context,
        "saved_portfolio_sectors",
        lambda **named: asked.append(named["session"]) or {"by_listing": known},
    )
    operations = _operations("5", tmp_path)
    operations.workspace_manifest = "manifest"
    operations.application.ledger.load_program = lambda name: name
    readback = {
        "realized_performance": {"source_book_task_id": str(UUID(int=7))},
        "schedule": {"formation_session": "2026-12-18"},
        "publication": {"pending_proposal": None},
        "position_rows": [{"listing_id": listing, "name": listing.upper()} for listing in "ad"],
    }
    held, listed = day_facts.day_sectors(operations, readback, SimpleNamespace())
    assert (asked, held) == ([date(2026, 12, 18)], {"A": "Energy"})
    assert listed == {"Energy": 25.0, "Technology": 50.0, "": 25.0}


@pytest.mark.proves("product_host.a_day_says_what_its_entry_could_not_buy")
def test_a_day_names_each_company_the_entry_before_could_not_buy():
    """Only one planned, not held before and not bought; one held on and one sold are the day's
    own. A record without a missed order asks nothing more."""
    labels = dict(zip("abcd", ("KDP", "HAS", "MPC", "BKR"), strict=True))
    entered = {
        "missed_executions": 2,
        "target_weights": [0.00496, 0.02, 0.0, 0.004],
        "pretrade_weights": [0.0, 0.01, 0.02, 0.0],
        "entry": {"weights": [0.0, 0.02, 0.0, 0.0], "schedule": {"entry_session": "2026-12-23"}},
    }
    asked = []
    operations = SimpleNamespace(
        data_issues=SimpleNamespace(
            left_out=lambda day: (
                asked.append(day) or [{"why": "data.left_out.prices", "symbols": ["KDP", "GEN"]}]
            )
        ),
    )
    update = {"publication": {"active_entry": entered}, "listing_labels": labels}
    said = day_facts.day_put_off(operations, update)
    assert [(row["listing_id"], row["name"], row["planned"], row["why"]) for row in said] == [
        ("a", "KDP", "0.50%", "data.left_out.prices"),
        ("d", "BKR", "0.40%", ""),
    ]
    assert {row["since"] for row in said} == {"2026-12-23"} and asked == [date(2026, 12, 23)]
    for none in (None, entered | {"missed_executions": 0}):
        assert day_facts.day_put_off(None, {"publication": {"active_entry": none}}) == []


AXIS = ("a", "b", "c", "d")


def _chosen(*parts, position=3, **checkpoint):
    """Why a day's positions changed, of a book two scores choose one of by turns in two parts:
    `parts` holds each score's own (component, scores, the part due today, the other part)."""
    rules = {"top_k": 1, "exit_rank": 2, "tranches": 2, "review_phase": 0}
    components = tuple(SimpleNamespace(component_id=name) for name, *_ in parts)
    held = {None: (0.0,) * 4} | {a: tuple(0.5 * (a == b) for b in AXIS) for a in AXIS}
    recipe = SimpleNamespace(**rules, components=components)
    running = SimpleNamespace(**{"recipe": recipe, "selected_book": None} | checkpoint)
    proposal = {
        "input": {
            "components": [
                {
                    "ordered_listing_ids": list(scores),
                    "scores": list(scores.values()),
                    "decision_eligible": [listing != "d" for listing in scores],
                }
                for _, scores, _, _ in parts
            ]
        },
        "book": {
            "next_position": position,
            "sleeves": [held[one] for _, _, due, other in parts for one in (other, due)],
        },
    }
    readback = {
        "publication": {"pending_proposal": proposal},
        "listing_labels": {listing: listing.upper() for listing in AXIS},
    }
    return day_facts.day_chosen(readback, running)


@pytest.mark.proves("product_host.a_days_change_names_the_score_that_made_it")
def test_a_change_names_the_score_and_the_rank_that_made_it():
    """Only the part of the book due that day is chosen again: who enters it and who leaves it, by
    the engine's own choice over the day's sealed scores."""
    trend = ("TREND", {"a": 1.0, "b": 9.0, "c": 5.0, "d": 8.0}, "a", "c")
    rebound = ("REBOUND", {"c": 9.0, "a": 7.0, "d": None}, "d", "c")
    said = _chosen(trend, rebound)
    assert said["rule"] == {"picks": 1, "leaves": 2, "parts": 2}
    assert said["ranks"] == {
        "B": {"in": ("TREND", 1)},
        "A": {"out": ("TREND", 3)},
        "C": {"in": ("REBOUND", 1)},
        "D": {"out": ("REBOUND", None)},
    }
    holds = {"B": [("TREND", 1)], "C": [("TREND", 2), ("REBOUND", 1)]}
    assert said["holds"] == holds, "what each score holds once the day is done"
    kept = ("TREND", {"a": 5.0, "b": 9.0, "c": 1.0, "d": None}, "a", None)
    assert _chosen(kept)["ranks"] == {}, "one still inside its limit stays"


@pytest.mark.proves("product_host.a_days_change_names_the_score_that_made_it")
def test_a_book_weighed_whole_and_a_day_without_a_proposal_name_no_score():
    one = ("TREND", dict.fromkeys(AXIS, 1.0), "a", "c")
    assert _chosen(one, selected_book="a whole one") == {}
    assert day_facts.day_chosen({"publication": {"pending_proposal": None}}, None) == {}


def _update(task, *, brought=None, final=True, to=(), status="SUCCEEDED", code=None):
    """An update as History lists it whole: a finished one by the day it brought, any other by the
    sessions it was to decide on."""
    return {
        "task_id": task,
        "status": status,
        "failure_code": code,
        "strategy_package_id": "TREND",
        "positions_session": brought,
        "final_delivery": None if brought is None else final,
        "decision_sessions": list(to),
    }


DOUBT = "data.truth_review_required"
FIRST = [
    _update("first", brought="2026-12-23"),
    _update("first", brought="2026-12-22", final=False),
]
HELD_UP = _update("held up", to=["2026-12-23"], status="BLOCKED", code=DOUBT)
UNDER_WAY = _update("under way", to=["2026-12-23", "2026-12-24"], status="RUNNING")
CAUGHT_UP = [
    _update("caught up", brought="2026-12-28"),
    _update("caught up", brought="2026-12-24", final=False),
]


@pytest.mark.proves("product_host.why_a_day_has_no_positions_follows_the_calendar")
@pytest.mark.parametrize(
    ("day", "updates", "why"),
    [
        ("2026-12-24", [HELD_UP, *FIRST], {"why": "stopped", "task": "held up", "code": DOUBT}),
        (
            "2026-12-24",
            [HELD_UP | {"status": "RECOVERY_REQUIRED"}, *FIRST],
            {"why": "stopped", "task": "held up", "code": DOUBT},
        ),
        ("2026-12-24", [HELD_UP], {"why": "stopped", "task": "held up", "code": DOUBT}),
        (
            "2026-12-24",
            [HELD_UP | {"status": "CANCELLED"}, *FIRST],
            {"why": "cancelled", "task": "held up", "code": DOUBT},
        ),
        (
            "2026-12-24",
            [UNDER_WAY, HELD_UP, *FIRST],
            {"why": "running", "task": "under way", "code": None},
        ),
        ("2026-12-28", [UNDER_WAY], {"why": "running", "task": "under way", "code": None}),
        ("2026-12-24", [*CAUGHT_UP, HELD_UP, *FIRST], {"why": "later", "at": "2026-12-28"}),
        ("2026-12-21", [HELD_UP, *FIRST], {"why": "before", "at": "2026-12-23"}),
        ("2026-12-22", FIRST, {"why": "before", "at": "2026-12-23"}),
        ("2026-12-25", [HELD_UP, *FIRST], {"why": "closed"}),
        ("2026-12-27", [HELD_UP, *FIRST], {"why": "closed"}),
        ("2026-12-28", [HELD_UP, *FIRST], {"why": "waits", "package": "TREND"}),
        ("2026-12-29", [HELD_UP, *FIRST], {"why": "ahead"}),
        ("2026-12-23", FIRST, {"why": "another"}),
        ("2026-12-24", [], {"why": "none"}),
    ],
    ids=[
        "its update stopped",
        "one that goes on only by a command",
        "its update stopped and no day ever had any",
        "its update was cancelled",
        "a second one is under way",
        "the second day of one under way",
        "a later update made it up",
        "before the first day",
        "computed on the way to the first day",
        "a holiday",
        "a Sunday",
        "today, not updated yet",
        "a day to come",
        "another update holds it",
        "no day ever had any",
    ],
)
def test_a_day_without_positions_says_why_by_the_calendar_and_the_updates(day, updates, why):
    """Asked on Monday 28 December 2026, the first session after Christmas."""
    assert why_no_positions(day, date(2026, 12, 28), updates, market("XNYS")) == why


@pytest.mark.proves("product_host.why_a_day_has_no_positions_follows_the_calendar")
def test_a_closed_day_before_the_next_session_is_closed_and_any_later_day_is_ahead():
    """Asked on Thursday 24 December 2026: Christmas and the weekend stand before the next one."""
    days = ("2026-12-25", "2026-12-27", "2026-12-28", "2030-12-25")
    why = [why_no_positions(day, date(2026, 12, 24), FIRST, market("XNYS"))["why"] for day in days]
    assert why == ["closed", "closed", "ahead", "ahead"]


@pytest.mark.proves("product_host.a_studys_record_pairs_each_day_with_its_own_return")
def test_a_study_read_over_a_part_of_its_days_pairs_each_with_its_own_return():
    """The study ran 24 sessions. A report on 20 of them pairs each with its own return; one on
    19, or on a single one, is too short to say anything of its model."""
    days = [date(2026, 1, day) for day in range(1, 25)]
    facts = [
        SimpleNamespace(formation_session=day, total_predicted_volatility=day.day / 1000)
        for day in days[1:21]
    ]
    shown = list(facts)
    ledger = SimpleNamespace(
        load_result=lambda _hash: SimpleNamespace(
            report_hash="r", economic_ledger_hash="e", execution_ledger_hash="x"
        ),
        load_report=lambda _hash: SimpleNamespace(risk_facts=shown),
        load_economics=lambda _hash: SimpleNamespace(
            net_simple_returns=[one.day / 100 for one in days]
        ),
        load_execution=lambda _hash: SimpleNamespace(formation_sessions=tuple(days)),
    )
    pipeline = SimpleNamespace(find_for_task=lambda _task: SimpleNamespace(result_hash="s"))
    host = SimpleNamespace(application=SimpleNamespace(ledger=ledger, pipeline=pipeline))

    record = day_facts.study_record(host, str(uuid4()))

    assert record.sessions == tuple(days[1:21])
    assert record.came.tolist() == pytest.approx(10 * record.expected)
    for few in (19, 1):
        shown[:] = facts[:few]
        with pytest.raises(NotHeld, match=r"book_risk\.study_too_short"):
            day_facts.study_record(host, str(uuid4()))


@pytest.mark.proves("product_host.a_days_holdings_stand_beside_the_whole_list")
def test_a_trained_book_was_chosen_from_those_its_own_models_scored(monkeypatch, tmp_path):
    """Whatever list the workspace has now: each part's scored companies that could be chosen, at
    the moment the record gives the book's day, and no other strategy's of that day."""
    asked = {
        "components": [
            {
                "ordered_listing_ids": ["d", "a", "b"],
                "scores": [0.1, None, 0.3],
                "decision_eligible": [True, True, False],
            },
            {"ordered_listing_ids": ["c"], "scores": [0.2], "decision_eligible": [True]},
        ]
    }

    def day(publication, moment):
        return {"publication": publication, "day": "2026-12-22", "at": moment}

    chains = [{"days": [day("mine", 5)]}, {"days": [day("another", 9)]}]
    owner = portfolio_result_context
    monkeypatch.setattr(owner, "read_forward_record", lambda: {"records": chains})
    monkeypatch.setattr(
        *(owner, "lived_days"),
        lambda record: {
            date.fromisoformat(one["day"]): one["at"]
            for chain in record["records"]
            for one in chain["days"]
        },
    )
    body = {"publication": {"pending_proposal": {"input": asked}}, "history": []}
    formed, of = date(2026, 12, 22), owner.list_of_book
    names = ("c", "d")
    assert of(tmp_path, body, SimpleNamespace(content_hash="mine"), formed) == (names, 5)
    assert of(tmp_path, body, SimpleNamespace(content_hash="unknown"), formed) == (names, None)
    none = {"publication": {"pending_proposal": None}, "history": []}
    assert of(tmp_path, none, SimpleNamespace(content_hash="mine"), formed) == ((), None)
    with pytest.raises(NotHeld, match=r"book_risk\.list_not_known"):
        day_facts.day_ranks(_operations("5", tmp_path), formed, (), None, "made with")
    # neither today's clock nor today's factors answer for a day whose own are in no record
    for known_us, factors in ((None, "made with"), (5, None), (5, "e" * 64)):
        with pytest.raises(NotHeld, match=r"book_risk\.ranks_not_known"):
            day_facts.day_ranks(_operations("5", tmp_path), formed, names, known_us, factors)


@pytest.mark.proves("product_host.a_days_holdings_stand_beside_the_whole_list")
def test_a_books_prices_stand_on_its_own_sessions_without_the_index(told, monkeypatch):
    """The index is one more column, empty where the workspace holds none: neither the days nor a
    company's own worth hang on it."""
    market = MarketDataRepository(told)
    listing = (
        market.current_quality_filtered_research_manifest(
            market_profile_id="us-current-index-research"
        )
        .listings[0]
        .listing_id
    )
    operations = _operations("5", told)
    through = index_sessions(told)[-1]
    beside = day_facts.price_history(operations, (listing,), through)
    monkeypatch.setattr(day_facts, "index_prices", lambda _workspace: None)
    alone = day_facts.price_history(operations, (listing, "nobody"), through)
    assert np.isfinite(beside.index).any() and np.isnan(alone.index).all()
    assert alone.sessions[-1] == beside.sessions[-1] == through
    since = -len(alone.sessions)
    np.testing.assert_array_equal(alone.worth[:, 0], beside.worth[since:, 0])
    assert np.isnan(alone.worth[:, 1]).all()
    assert alone.sessions == tuple(alone.calendar.tolist())
    with pytest.raises(NotHeld, match=r"book_risk\.prices_too_few"):
        day_facts.price_history(operations, ("nobody",), through)


@pytest.mark.proves("product_host.a_days_holdings_stand_beside_the_whole_list")
def test_two_lists_of_two_exchanges_keep_their_days_beside_one_index(monkeypatch, tmp_path):
    """Hong Kong was closed on 1 October 2025 and New York was not: the index keeps that day of its
    own beside both lists, and each list has the sessions of its own exchange."""
    first, last = date(2025, 9, 22), date(2025, 10, 10)
    home, away = "a New York name", "a Hong Kong name"
    of = {home: market("XNYS"), away: market("XHKG")}
    exchanges = {one: day_facts.market_days.sessions(of[one], first, last) for one in of}
    monkeypatch.setattr(day_facts, "listing_market", lambda listings: of[listings[0]])

    def priced(listing):
        days = exchanges[listing]
        level = 100.0 + np.arange(len(days), dtype=np.float64)
        return SimpleNamespace(
            sessions=days,
            total_return=level,
            open_split_adjusted=level,
            close_split_adjusted=level,
            dividends=np.zeros(len(days)),
        )

    monkeypatch.setattr(day_facts, "index_prices", lambda _workspace: (None, home))
    monkeypatch.setattr(day_facts, "raw_prices", lambda *_asked: {home: priced(home)})
    monkeypatch.setattr(
        *(day_facts, "listing_prices"),
        lambda _workspace, listings, *_span, **_more: {one: priced(one) for one in listings},
    )
    closed = date(2025, 10, 1)
    for listing in (home, away):
        held = day_facts.price_history(_operations("5", tmp_path), (listing,), last)
        assert held.sessions == tuple(exchanges[listing].tolist())
        assert held.fund.sessions == tuple(exchanges[home].tolist())
        assert np.isfinite(held.fund.worth).all() and np.isfinite(held.worth).all()
        assert (closed in held.sessions, closed in held.fund.sessions) == (listing == home, True)
