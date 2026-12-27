"""What a tool is told of a thing by its name (composition.named_courses)."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import numpy as np
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition import company_days, named_courses
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.protocols.plugin_contract.readers import NotHeld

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
        "history": SimpleNamespace(read_sql=_two_at_a_time),
        "company_names": lambda *_: {},
        "listed_companies": lambda _m, _r, _e, language: {
            listed[one]: (one, title) for one, title in titles[language].items()
        },
        "index_listing": lambda _workspace: "spy",
        "listing_prices": lambda _w, wanted, *_: {one: prices[one] for one in wanted},
        "index_sessions": lambda _workspace: tuple(DAYS.astype(object)),
    }
    for name, value in replacements.items():
        monkeypatch.setattr(named_courses, name, value)
    registry = SimpleNamespace(
        entries=[SimpleNamespace(ticker="GME"), SimpleNamespace(ticker="KO")]
    )
    return SimpleNamespace(
        review=SimpleNamespace(registry=registry),
        workspace_session=SimpleNamespace(workspace=tmp_path),
        activations=SimpleNamespace(running=lambda: ()),
        workspace_manifest=SimpleNamespace(decision_updates=()),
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
def test_the_index_and_a_companys_own_sector_come_with_it_in_one_read(host):
    def names(*asked):
        return [one.name for one in named_courses.courses(host, asked, beside=True)]

    assert names("NVDA", "META") == ["NVDA", "META", "SPY", "sector:Technology"]
    assert names("SPY") == ["SPY"]
    assert names("sector:Technology") == ["sector:Technology", "SPY"]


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
@pytest.mark.parametrize(
    ("asked", "code"), [("GME", "share_not_held"), ("book", "nothing_at_work")]
)
def test_what_is_known_and_not_held_says_which(host, asked, code):
    with pytest.raises(NotHeld, match=f"analysis.{code}"):
        named_courses.courses(host, [asked])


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
    prices = named_courses.listing_prices(None, ["nvda", "spy"])
    kept = np.array([0, 1, 3])
    held = {
        one: SimpleNamespace(**{name: rows[kept] for name, rows in vars(own).items()})
        for one, own in prices.items()
    }
    monkeypatch.setattr(named_courses, "listing_prices", lambda *_: held)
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
def test_the_book_is_the_running_strategys_latest_day_and_is_read_once(host, monkeypatch):
    """A stopped one's later day is not it, nor is an earlier day whose review has come."""
    read = []
    days = [
        _day("old", "2026-12-24", "stopped", "3"),
        _day("new", "2026-12-23", "latest", "2"),
        _day("new", "2026-12-22", "reviewed", "1"),
    ]
    listing = {"entries": days, "blocked_entries": []}
    host._research_history = lambda: SimpleNamespace(
        listing=lambda limit: listing, checkpoint=lambda named: SimpleNamespace(entry=named)
    )
    monkeypatch.setattr(
        company_days,
        "published_update",
        lambda _operations, chosen: read.append(chosen["update_task_id"]) or {"chosen": chosen},
    )
    host.activations.running = lambda: ("new",)
    host.workspace_manifest.decision_updates = [
        SimpleNamespace(strategy_package_id=one, checkpoint_hash=one) for one in ("old", "new")
    ]
    first, again = named_courses._at_work(host), named_courses._at_work(host)
    assert first is again
    assert read == ["latest"]

    del days[1:]
    with pytest.raises(NotHeld, match=r"analysis\.strategy_without_a_day"):
        named_courses._at_work(host)
    host.activations.running = lambda: ()
    with pytest.raises(NotHeld, match=r"analysis\.nothing_at_work"):
        named_courses._at_work(host)
