"""What a tool is told of a thing by its name (composition.named_courses)."""

from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace

import numpy as np
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition import (
    agent_tables,
    company_days,
    named_courses,
    tool_calls,
)
from alphalattice.control.product_host.composition.strategy_activation import StrategyActivation
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.investment.portfolio_strategy_lab.application.advancement_task import (
    ADVANCEMENT_TASK_KIND,
)
from alphalattice.protocols.plugin_contract.readers import NotHeld, TableColumn, TableRows

TEST_SOURCE = "src/alphalattice/control/product_host/composition/named_courses.py"
DAYS = np.array([date(2026, 12, day) for day in (16, 17, 18, 21)], dtype="datetime64[D]")
COMPANIES = [
    ["BRK.B", "", "Berkshire Hathaway", "Financial Services"],
    ["META", "FB", "Meta Platforms", "Technology"],
    ["NVDA", "", "Nvidia", "Technology"],
    ["SPY", "", None, None],
]
CHINESE = {"NVDA": "英伟达", "META": "Meta", "BRK.B": "伯克希尔哈撒韦"}


def _prices(closes, opens, *, paid=0.0, first=0):
    closes, opens = np.array(closes[first:], float), np.array(opens[first:], float)
    dividends = np.zeros(len(closes))
    dividends[-1] = paid
    return SimpleNamespace(
        sessions=DAYS[first:],
        total_return=closes / closes[0],
        close_split_adjusted=closes,
        open_split_adjusted=opens,
        volume_split_adjusted=np.full(len(closes), 10.0),
        dividends=dividends,
    )


def _two_at_a_time(statement):
    """The register's answer cut after two rows, as a long one is after a thousand. It takes no
    writer: a look reads the register as it stands."""
    after = statement.partition("symbol > '")[2].partition("'")[0]
    left = [row for row in COMPANIES if row[0] > after]
    return {"rows": left[:2], "truncated": len(left) > 2}


@pytest.fixture
def host(monkeypatch, tmp_path):
    """A workspace of three companies and SPY on four days, and one strategy at work."""
    prices = {
        "nvda": _prices([10, 11, 12, 15], [10, 10, 12, 14], paid=1.0),
        "meta": _prices([20, 20, 22, 22], [20, 20, 20, 22], first=1),
        "brk": _prices([5, 5, 5, 5], [5, 5, 5, 5]),
        "spy": _prices([100, 100, 110, 121], [100, 100, 105, 110]),
    }
    listed = {"NVDA": "nvda", "META": "meta", "BRK.B": "brk", "SPY": "spy"}
    manifest = SimpleNamespace(
        listings=[SimpleNamespace(symbol=one, listing_id=of) for one, of in listed.items()]
    )
    market = SimpleNamespace(source_admission_manifest=lambda **_: manifest)
    titles = {"en": {row[0]: row[2] for row in COMPANIES[:3]}, "zh": CHINESE}
    replacements = {
        "MarketDataRepository": lambda _workspace: market,
        "market_store": lambda found: found,
        "prepared_index": lambda _workspace: (market, "spy"),
        "history": SimpleNamespace(read_sql=_two_at_a_time, opened_log=lambda: None),
        "company_names": lambda *_: {},
        "listed_companies": lambda _m, _r, _e, language: {
            listed[one]: (one, title) for one, title in titles[language].items()
        },
        "index_listing": lambda _workspace: "spy",
        "listing_prices": lambda _w, wanted, *_, asked_for: {one: prices[one] for one in wanted},
        "last_priced": lambda _workspace: DAYS[-1].item(),
    }
    for name, value in replacements.items():
        monkeypatch.setattr(named_courses, name, value)
    return SimpleNamespace(
        review=None,
        workspace_session=SimpleNamespace(workspace=tmp_path),
        activations=SimpleNamespace(running=lambda _: ()),
        workspace_manifest=SimpleNamespace(decision_updates=()),
        goals=SimpleNamespace(first_use=lambda: None, preparation_completed=lambda: False),
        _research_history=lambda: SimpleNamespace(
            listing=lambda limit: {"entries": [], "blocked_entries": []},
            checkpoint=lambda _: SimpleNamespace(activated_at=None),
        ),
        todays={},
    )


def _worth(course):
    return course.worth[:, 0] / course.worth[0, 0]


@pytest.mark.proves("product_host.a_name_means_one_thing_to_every_tool")
def test_a_symbol_stands_for_the_company_that_trades_under_it_today(host):
    """In any case, with a full stop or a hyphen, and by the symbol it had before."""
    nvda, brk, meta = named_courses.courses(host, ["nvda", "BRK-B", "FB"])
    assert [one.name for one in (nvda, brk, meta)] == ["NVDA", "BRK.B", "META"]
    assert [one.listing for one in (nvda, brk, meta)] == ["nvda", "brk", "meta"]
    assert {one.market for one in (nvda, brk, meta)} == {DAYS[-1].item()}
    assert (nvda.kind, nvda.title, nvda.sector) == ("SHARE", "Nvidia", "Technology")
    assert _worth(nvda) == pytest.approx([1.0, 1.1, 1.2, 1.5])
    assert nvda.price == pytest.approx([10, 11, 12, 15])
    assert nvda.traded == pytest.approx([100, 110, 120, 150])
    assert meta.index / meta.index[0] == pytest.approx([1.0, 1.1, 1.21])


@pytest.mark.proves("product_host.a_name_means_one_thing_to_every_tool")
@pytest.mark.parametrize("word", ["Technology", "科技"])
def test_an_industry_goes_by_its_word_in_either_language(host, word):
    """Its companies stand on the index's sessions, one with no price yet left empty."""
    (sector,) = named_courses.courses(host, [f"sector:{word}"])
    assert (sector.name, sector.kind) == ("sector:Technology", "SECTOR")
    assert sector.worth.shape == (4, 2)
    assert np.isnan(sector.worth[0]).sum() == 1
    assert set(sector.members) == {"NVDA", "META"}
    alone = sector.without("META")
    assert alone.members == ("NVDA",)
    assert _worth(alone) == pytest.approx([1.0, 1.1, 1.2, 1.5])
    assert alone.without("NVDA") is None


@pytest.mark.proves("product_host.a_name_means_one_thing_to_every_tool")
def test_the_index_and_a_companys_own_sector_come_with_it_in_one_read(host, monkeypatch):
    def names(*asked):
        return [one.name for one in named_courses.courses(host, asked, beside=True)]

    assert names("NVDA", "META") == ["NVDA", "META", "SPY", "sector:Technology"]
    assert names("sector:Technology") == ["sector:Technology", "SPY"]
    monkeypatch.setattr(named_courses, "register", None)  # the index alone looks no company up
    assert names("SPY") == ["SPY"]


@pytest.mark.proves("product_host.a_name_means_one_thing_to_every_tool")
@pytest.mark.parametrize(
    ("asked", "nearest"),
    [("NVDIA", ["NVDA"]), ("英伟达", ["NVDA"]), ("berkshire", ["BRK.B"])],
    ids=["a slip", "a name in Chinese", "a part of a name"],
)
def test_an_unknown_name_is_refused_with_the_nearest_and_never_guessed(host, asked, nearest):
    with pytest.raises(NotHeld, match=r"analysis\.name_unknown") as refused:
        named_courses.courses(host, ["SPY", asked])
    assert refused.value.said == {"asked": asked, "nearest": nearest}


@pytest.mark.proves("product_host.a_name_means_one_thing_to_every_tool")
def test_a_book_asked_for_with_no_strategy_at_work_says_so(host):
    with pytest.raises(NotHeld, match=r"analysis\.nothing_at_work"):
        named_courses.courses(host, ["book"])


@pytest.mark.proves("product_host.a_name_means_one_thing_to_every_tool")
@pytest.mark.parametrize(
    ("code", "said"),
    [
        ("experience.sql_refused", "analysis.prices_not_held"),
        ("data_layer.history_unavailable", "data_layer.history_unavailable"),
    ],
    ids=["no prices yet", "a reader that did not answer"],
)
def test_a_register_that_did_not_answer_is_never_told_as_no_prices(host, monkeypatch, code, said):
    """Only a workspace without prices sends the person to prepare them."""

    def read_sql(statement):
        raise DataError("the reader's words", code=code)

    monkeypatch.setattr(named_courses, "history", SimpleNamespace(read_sql=read_sql))
    with pytest.raises((NotHeld, DataError)) as refused:
        named_courses.courses(host, ["NVDA"])
    assert public_failure(refused.value, "unknown") == said


@pytest.mark.proves("product_host.a_name_means_one_thing_to_every_tool")
def test_beside_a_strategy_a_share_is_counted_from_open_to_open(host, monkeypatch):
    """Both on one clock: the strategy trades at the open. A dividend is in the share's return."""
    from alphalattice.control.product_host.composition import strategy_board

    rows = [
        {"session": str(day), "net_simple_return": came}
        for day, came in zip(DAYS, (0.5, -0.5, 0.0, 0.0), strict=True)
    ]
    monkeypatch.setattr(strategy_board, "saved_books", lambda _operations: {"trend": "book"})
    monkeypatch.setattr(strategy_board, "book_series", lambda _operations, _task: rows)
    monkeypatch.setattr(named_courses, "book_cost", lambda _operations, task: {"book": "7"}[task])
    share, own = named_courses.courses(host, ["NVDA", "strategy:trend"])
    assert {share.clock, own.clock} == {"OPEN"}
    assert _worth(share) == pytest.approx([1.0, 1.0, 1.2, 1.2 * 15 / 12])
    assert (own.name, own.kind, own.lived) == ("strategy:trend", "STRATEGY", None)
    assert (own.cost, share.cost) == ("7", None)
    assert _worth(own) == pytest.approx([1.0, 1.5, 0.75])
    assert list(own.sessions) == list(DAYS[1:])
    assert own.index / own.index[0] == pytest.approx([1.0, 1.05, 1.1])


@pytest.mark.proves("product_host.a_name_means_one_thing_to_every_tool")
def test_beside_a_judged_file_nothing_after_its_last_holding_is_read(host, monkeypatch):
    """The latest year stays closed to every other thing asked with it, and each says so."""
    from alphalattice.control.product_host.composition import strategy_board, strategy_judge_task

    asked, read = [], named_courses.listing_prices

    def prices(workspace, wanted, first, through, *, asked_for):
        asked.append(through)
        return read(workspace, wanted, first, through, asked_for=asked_for)

    days = {"sessions": [str(DAYS[0])], "strategy": [0.1]}
    judged = {"daily": days, "span": {"todays_members": False}}
    monkeypatch.setattr(strategy_board, "saved_books", lambda _operations: {})
    monkeypatch.setattr(strategy_judge_task, "strategy_files", lambda _workspace: ("mine",))
    monkeypatch.setattr(strategy_judge_task, "judged_file", lambda *_: judged)
    monkeypatch.setattr(named_courses, "listing_prices", prices)
    share, own = named_courses.courses(host, ["NVDA", "strategy:mine"])
    assert asked == [date(2026, 12, 18)]
    assert {share.open_to, own.open_to} == {date(2026, 12, 18)}
    assert (share.judged, own.judged) == (False, True)


@pytest.mark.proves("product_host.a_name_means_one_thing_to_every_tool")
@pytest.mark.parametrize("fund", [None, "spy"], ids=["no-index", "an-index-without-a-price"])
def test_a_held_book_gives_its_own_figures_without_the_index(host, monkeypatch, fund):
    """It stands on no price. What needs one is refused by its name, so the book is still told."""
    from alphalattice.control.product_host.composition import strategy_board

    rows = [
        {"session": str(day), "net_simple_return": came}
        for day, came in zip(DAYS, (0.5, -0.5, 0.0, 0.0), strict=True)
    ]
    monkeypatch.setattr(strategy_board, "saved_books", lambda _operations: {"trend": "book"})
    monkeypatch.setattr(strategy_board, "book_series", lambda _operations, _task: rows)
    monkeypatch.setattr(named_courses, "book_cost", lambda _operations, _task: None)
    monkeypatch.setattr(named_courses, "index_listing", lambda _workspace: fund)
    monkeypatch.setattr(named_courses, "listing_prices", lambda *_, asked_for: {})
    (own,) = named_courses.courses(host, ["strategy:trend"])
    assert _worth(own) == pytest.approx([1.0, 1.5, 0.75]) and np.isnan(own.index).all()
    assert named_courses.courses(host, ["strategy:trend"], beside=True)[0].name == own.name
    for asked, lacks in (("SPY", "SPY"), ("NVDA", "NVDA")):
        with pytest.raises(NotHeld) as refused:
            named_courses.courses(host, ["strategy:trend", asked])
        assert refused.value.said["asked"] == lacks


@pytest.mark.proves("product_host.a_name_means_one_thing_to_every_tool")
def test_every_company_is_named_by_one_read_an_ask(host, monkeypatch):
    read, listed = [], named_courses.listed_companies
    monkeypatch.setattr(
        named_courses, "listed_companies", lambda *asked: read.append(asked[3]) or listed(*asked)
    )
    shares = named_courses.courses(host, ["NVDA", "META", "BRK.B"])
    assert [one.title for one in shares] == ["Nvidia", "Meta Platforms", "Berkshire Hathaway"]
    assert read == ["en"]


@pytest.mark.proves("product_host.a_name_means_one_thing_to_every_tool")
def test_a_session_a_share_has_no_price_on_stands_empty_between_its_others(host, monkeypatch):
    """The exchange was open: the share's days keep the place, and no return is made over it,
    though not even the index has a price there."""
    prices = named_courses.listing_prices(None, ["nvda", "spy"], asked_for=())
    kept = np.array([0, 1, 3])
    held = {
        one: SimpleNamespace(**{name: rows[kept] for name, rows in vars(own).items()})
        for one, own in prices.items()
    }
    monkeypatch.setattr(named_courses, "listing_prices", lambda *_, asked_for: held)
    (share,) = named_courses.courses(host, ["NVDA"])
    assert list(share.sessions) == list(DAYS)
    assert np.isnan([share.worth[2, 0], share.price[2], share.traded[2]]).all()
    assert np.isfinite(share.daily()).tolist() == [True, False, False]


def _day(package, session, publication, at):
    book = {"update_task_id": publication, "update_publication_hash": publication}
    return {
        "kind": "CONTINUOUS_UPDATE",
        "final_delivery": True,
        "strategy_package_id": package,
        "positions_session": session,
        "checkpoint_hash": package,
        "recorded_at": at,
        "book": book,
    }


@pytest.mark.proves("product_host.a_name_means_one_thing_to_every_tool")
@pytest.mark.parametrize(
    ("running", "additions", "blocked", "expected"),
    [
        pytest.param((), (), (), ("first-use", False), id="first use alone"),
        pytest.param(("first",), (), (), ("first-use", True), id="at work before a settled day"),
        pytest.param(("first",), ("daily",), (), ("daily", True), id="after a day"),
        pytest.param(
            ("first", "second"),
            ("daily", "other", "stopped"),
            (),
            ("daily", True),
            id="a stopped strategy delivered later",
        ),
        pytest.param(
            ("first", "second"),
            ("daily", "same-day"),
            (),
            ("daily", True),
            id="the longest running",
        ),
        pytest.param(
            ("first", "second"),
            ("same-day",),
            ("same day of the earlier strategy",),
            ("same-day", True),
            id="unreadable same day of the earlier strategy",
        ),
        pytest.param(("first",), ("new-list",), (), ("new-list", True), id="list revised"),
        pytest.param(
            ("first",), ("previous-run",), (), "waiting-after-restart", id="same file starts again"
        ),
        pytest.param(
            ("first", "second"),
            ("previous-run", "same-day"),
            ("unreadable previous run",),
            ("same-day", True),
            id="a second strategy delivers while the new run waits",
        ),
        pytest.param(("first",), (), (), "same-view", id="manifest replaced during selection"),
        pytest.param(("first",), (), ("unread",), None, id="latest delivery unreadable"),
        pytest.param(
            ("first",),
            ("daily",),
            ("later day ended earlier",),
            None,
            id="unreadable later holdings day",
        ),
        pytest.param(
            ("first",),
            ("daily",),
            ("old day ended later",),
            ("daily", True),
            id="unreadable earlier holdings day",
        ),
        pytest.param(
            ("first",),
            ("daily",),
            ("unknown kind",),
            None,
            id="unreadable unknown holdings day",
        ),
        pytest.param(
            ("second",), ("stopped",), (), "running-without-delivery", id="running without delivery"
        ),
        pytest.param(("second",), ("stopped",), (), "open-goal", id="running with an open goal"),
        pytest.param(
            ("first",), ("daily",), ("same unreadable day",), None, id="unreadable chosen day"
        ),
        pytest.param((), ("restored",), (), ("restored", False), id="restored without activation"),
    ],
)
def test_book_reads_the_latest_eligible_publication(
    host, monkeypatch, running, additions, blocked, expected
):
    """Activity and restoration affect selection, and the delivery is read once."""
    read = []
    first = _day("first", "2026-12-21", "first-use", "2026-12-18T22:00:00+00:00")
    later = {
        "daily": _day("first", "2026-12-22", "daily", "2026-12-21T22:00:00+00:00"),
        "other": _day("second", "2026-12-23", "other", "2026-12-22T22:00:00+00:00"),
        "same-day": _day("second", "2026-12-22", "same-day", "2026-12-20T22:00:00+00:00"),
        "stopped": _day("old", "2026-12-24", "stopped", "2026-12-23T22:00:00+00:00"),
        "new-list": _day("first", "2026-12-22", "new-list", "2026-12-21T22:00:00+00:00"),
        "restored": _day("first", "2026-12-22", "restored", "2026-12-21T22:00:00+00:00"),
    }
    later["new-list"]["checkpoint_hash"] = "same-try-new-list"
    later["previous-run"] = _day("first", "2026-12-23", "earlier", "2026-12-22T18:00:00+00:00")
    later["previous-run"]["checkpoint_hash"] = "earlier-first"
    if "previous-run" in additions:
        first["checkpoint_hash"] = "earlier-first"
    unread = {
        "unread": {"kind": ADVANCEMENT_TASK_KIND},
        "later day ended earlier": {
            "kind": ADVANCEMENT_TASK_KIND,
            "ended_at": "2026-12-20T22:00:00+00:00",
            "positions_sessions": ["2026-12-23"],
        },
        "old day ended later": {
            "kind": ADVANCEMENT_TASK_KIND,
            "ended_at": "2026-12-23T22:00:00+00:00",
            "positions_sessions": ["2026-12-21"],
        },
        "same unreadable day": {
            "kind": ADVANCEMENT_TASK_KIND,
            "positions_sessions": ["2026-12-22"],
        },
        "same day of the earlier strategy": {
            "kind": ADVANCEMENT_TASK_KIND,
            "strategy_package_id": "first",
            "checkpoint_hash": "first",
            "positions_sessions": ["2026-12-22"],
        },
        "unreadable previous run": {
            "kind": ADVANCEMENT_TASK_KIND,
            "strategy_package_id": "first",
            "checkpoint_hash": "earlier-first",
            "positions_sessions": ["2026-12-23"],
        },
        "unknown kind": {},
    }
    listing = {
        "entries": [first, *(later[name] for name in additions)],
        "blocked_entries": [
            {"failure_code": "research_history.entry_unreadable", **unread[one]} for one in blocked
        ],
    }
    host._research_history = lambda: SimpleNamespace(
        listing=lambda limit: listing,
        checkpoint=lambda named: SimpleNamespace(
            entry="first" if named in {"same-try-new-list", "earlier-first"} else named,
            history_hash="first" if named == "same-try-new-list" else named,
            activated_at=datetime.fromisoformat(
                "2026-12-18T19:00:00+00:00" if named == "second" else "2026-12-18T18:00:00+00:00"
            ),
        ),
    )
    monkeypatch.setattr(
        company_days,
        "published_update",
        lambda _operations, chosen: read.append(chosen["update_task_id"]) or {"chosen": chosen},
    )
    host.activations.running = lambda _: running
    host.workspace_manifest.decision_updates = [
        SimpleNamespace(strategy_package_id=one, checkpoint_hash=one) for one in running
    ]
    if expected == "same-view":
        expected = ("first-use", True)
        later_binding = SimpleNamespace(
            strategy_package_id="second", checkpoint_hash="second", closes_after=None, runs="file"
        )
        host.workspace_manifest.decision_updates[0].closes_after = None
        host.workspace_manifest.decision_updates[0].runs = "file"
        host.activations.manifest = lambda: SimpleNamespace(decision_updates=(later_binding,))
        host.activations.packages = dict
        host.activations.running = StrategyActivation.running.__get__(host.activations)
    if expected == "waiting-after-restart":
        with pytest.raises(NotHeld, match=r"analysis\.strategy_without_a_day") as refused:
            named_courses._at_work(host, include_stopped=True)
        assert "2026-12-23" in refused.value.said["detail"]
        assert read == []
    elif expected is None:
        with pytest.raises(NotHeld, match=r"research_history\.entry_unreadable") as refused:
            named_courses._at_work(host)
        if blocked == ("same unreadable day",):
            assert refused.value.said["positions_for"] == "2026-12-22"
        assert read == []
    elif expected in ("running-without-delivery", "open-goal"):
        goal = SimpleNamespace(goal_id="open") if expected == "open-goal" else None
        host.goals = SimpleNamespace(first_use=lambda: goal)
        with pytest.raises(NotHeld, match=r"analysis\.strategy_without_a_day") as refused:
            named_courses._at_work(host)
        assert refused.value.said["next_requests"] == {
            "strategy_status": {
                "operation": "RESEARCH_UPDATE_READBACK",
                "strategy_package_id": "second",
            }
        }
        assert "next_command" not in refused.value.said
        assert read == []
    else:
        task, in_use = expected
        selected = named_courses._at_work(
            host, include_stopped=not in_use or "previous-run" in additions
        )
        if "previous-run" in additions:
            assert len(selected.delivery_notes) == 1
            assert "2026-12-23" in selected.delivery_notes[0]
        assert selected.in_use == in_use
        assert read == [task]
        assert set(selected.stands) == (set(running) if len(running) > 1 else set())


@pytest.mark.proves("product_host.a_name_means_one_thing_to_every_tool")
def test_each_strategy_at_work_says_its_own_day_or_what_it_waits_for(host, monkeypatch):
    """One without a day, one whose day cannot be read and one that was refused its next day each
    say so in their own row, beside the one that is told."""
    waits = NotHeld("analysis.strategy_without_a_day", detail="Its first day is still to come.")
    chosen = named_courses.SelectedBook(
        {}, True, "reader", stands={"told": {}, "waits": waits, "lost": {"book": {}}}
    )
    host.automation = SimpleNamespace(
        refused_days=lambda: {"told": {"outcome": {"detail": "The prices are not in."}}}
    )

    def unreadable(*_):
        raise DataError("lost", code="research_history.entry_unreadable")

    monkeypatch.setattr(company_days, "published_update", unreadable)
    day = SimpleNamespace(schedule=SimpleNamespace(entry_session=date(2026, 12, 22)))
    rows = named_courses._each_at_work(host, chosen, "told", day, 20)
    assert [(one.package, one.day, one.holdings) for one in rows] == [
        ("told", date(2026, 12, 22), 20),
        ("waits", None, None),
        ("lost", None, None),
    ]
    assert rows[0].waits == "The prices are not in." and rows[2].waits
    assert rows[1].waits == "Its first day is still to come."


@pytest.mark.proves("product_host.a_name_means_one_thing_to_every_tool")
def test_a_stopped_strategy_has_no_performance_for_book(host, monkeypatch):
    """A stopped strategy can have returns in its delivery without answering this question."""
    delivered = {
        "strategy_package_id": "first",
        "task_id": "day",
        "publication": {"checkpoint_hash": "first"},
        "realized_performance": {"source_book_task_id": None},
    }
    host._research_history = lambda: SimpleNamespace(checkpoint=lambda _: object())
    monkeypatch.setattr(
        named_courses,
        "settled_days",
        lambda *_: [
            {
                "formation_session": "2026-12-16",
                "entry_session": "2026-12-17",
                "holding_end_session": "2026-12-18",
                "net_simple_return": 0.01,
            }
        ],
    )
    with pytest.raises(NotHeld, match=r"analysis\.nothing_at_work"):
        named_courses.courses(
            host, ["book"], read_book=lambda: named_courses.SelectedBook(delivered, False, None)
        )


def _file(monkeypatch, days, closes):
    """The reader of a person's files, over one file of closes; and how often it was opened."""
    opened = []

    def rows(_operations, path):
        opened.append(path)
        columns = {
            "day": TableColumn(np.array(days, dtype="datetime64[D]"), None),
            "close": TableColumn(np.array(closes, float), None),
            "nav": TableColumn(np.array(closes[::-1], float), None),
        }
        return TableRows(columns, DAYS, {}, None)

    monkeypatch.setattr(tool_calls, "rows_of", rows)
    return tool_calls._file_reader(None), opened


@pytest.mark.proves("product_host.a_name_means_one_thing_to_every_tool")
def test_a_file_stands_beside_a_name_and_neither_is_taken_for_the_other(host, monkeypatch):
    read, opened = _file(monkeypatch, DAYS, [50, 55, 55, 60])
    own, nvda = named_courses.courses(host, ["mine.csv:close", "NVDA"], read_file=read)
    assert [(one.name, one.kind) for one in (own, nvda)] == [
        ("mine.csv:close", "FILE"),
        ("NVDA", "SHARE"),
    ]
    assert _worth(own) == pytest.approx([1.0, 1.1, 1.1, 1.2])
    assert own.index / own.index[0] == pytest.approx([1.0, 1.0, 1.1, 1.21])
    assert own.own["read_as"] == "PRICE"
    with pytest.raises(NotHeld, match=r"analysis\.file_form"):
        named_courses.courses(host, ["mine.xlsx"], read_file=read)
    named_courses.courses(host, ["mine.csv:close", "mine.csv:nav"], read_file=read)
    counted = agent_tables._counted_as("a-folder/mine.csv:nav")
    assert "mine" not in counted and "nav" not in counted and counted.startswith("file:")
    assert agent_tables._counted_as("NVDA") == "NVDA"
    assert len(opened) == 1, "every column a question asks is of one edition of the file"


@pytest.mark.proves("product_host.a_name_means_one_thing_to_every_tool")
def test_an_account_is_judged_only_where_both_readings_of_its_payments_agree(host, monkeypatch):
    """As much as the account held is paid in on a day it moved. Both readings of its return are
    told, with what the other came to over the same days and nothing of which did better, and
    nothing of a day after the last one asked."""
    columns = {
        "day": TableColumn(np.array(DAYS, dtype="datetime64[D]"), None),
        "account_value": TableColumn(np.array([100.0, 220.0, 220.0, 220.0]), None),
        "deposit": TableColumn(np.array([0.0, 100.0, 0.0, 0.0]), None),
    }
    monkeypatch.setattr(tool_calls, "rows_of", lambda *_: TableRows(columns, DAYS, {}, None))
    read = tool_calls._file_reader(None)
    found = named_courses.courses(host, ["mine.csv", "NVDA"], read_file=read)
    assert tool_calls._as_if_before(found[1:], read) is None
    other = tool_calls._as_if_before(found, read)
    assert [_worth(one[0])[-1] for one in (found, other)] == pytest.approx([1.2, 1.1])
    assert other[1] is found[1]
    found[0].own["flows"]["doubt"] = {"why": "HOUR"}
    told = tool_calls._told_in_doubt(found)
    assert "+10.00%" in told.sentence and "+20.00%" in told.sentence and "Nvidia" in told.sentence
    assert "No lead" in told.sentence and not any(one.figures for one in told.subjects)
    assert [(one.name, one.figure) for one in told.lacks] == [("mine.csv", "return")]
    last = DAYS[2].item()
    bounded = named_courses.courses(
        host, ["mine.csv", "NVDA"], read_file=tool_calls._file_reader(None, None, last)
    )
    bounded[0].own["flows"]["doubt"] = {"why": "HOUR"}
    said = tool_calls._told_in_doubt(bounded, None, last).sentence
    assert str(DAYS[2]) in said and str(DAYS[3]) not in said
    euros = dict(columns) | {"currency": TableColumn(np.array(["EUR"] * 4, dtype=object), None)}
    monkeypatch.setattr(tool_calls, "rows_of", lambda *_: TableRows(euros, DAYS, {}, None))
    abroad = named_courses.courses(
        host, ["mine.csv", "NVDA"], read_file=tool_calls._file_reader(None)
    )
    assert tool_calls._in_other_money(abroad) and not tool_calls._in_other_money(found)


@pytest.mark.proves("product_host.a_name_means_one_thing_to_every_tool")
def test_a_file_alone_needs_no_price_and_no_register(host, monkeypatch):
    read, _opened = _file(monkeypatch, DAYS, [50, 55, 55, 60])
    monkeypatch.setattr(named_courses, "prepared_index", lambda _workspace: None)
    monkeypatch.setattr(named_courses, "index_listing", lambda _workspace: None)
    monkeypatch.setattr(named_courses, "history", None)
    (own,) = named_courses.courses(host, ["mine.csv:close"], read_file=read)
    assert _worth(own) == pytest.approx([1.0, 1.1, 1.1, 1.2])
