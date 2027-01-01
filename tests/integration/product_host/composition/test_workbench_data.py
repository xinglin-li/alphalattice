"""What the Data page reads: how far each kind of data goes and how much of the list it covers, and
why a company of the list is not used."""

from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest

from alphalattice.control.product_host.composition import workbench_data
from alphalattice.control.product_host.composition.workbench_data import read_workbench_data
from alphalattice.control.product_host.data_preparation import left_out
from alphalattice.control.workspace_runtime.verified_readbacks import VerifiedReadbacks
from alphalattice.interface.local_application.web import LocalWebError

TEST_SOURCE = "src/alphalattice/control/product_host/composition/workbench_data.py"
FIRST, SHORT, THROUGH = date(2026, 12, 14), date(2026, 12, 15), date(2026, 12, 16)
CHECKED, NOW = datetime(2026, 12, 22, 12), datetime(2026, 12, 22, 13, tzinfo=UTC)
READ = datetime(2026, 12, 21, 9, tzinfo=UTC)
NAMES = {
    "AAA": "Alpha Works",
    "BBB": "Beta Mills",
    "GAP": "Gap Holdings",
    "NEW": "Newly Listed",
    "ODD": "Odd Prices",
    "SEC": "No Sector",
}


def _listed(*symbols, small=False):
    return SimpleNamespace(
        has_small_sectors=small,
        listings=[SimpleNamespace(listing_id=one.lower(), symbol=one) for one in symbols],
        profile=SimpleNamespace(market_profile_id="us-current-index-research"),
    )


def _operations(record, *, small=False, **more_aside):
    """A workspace of six companies: two used, the others each missing something else."""
    market = SimpleNamespace(
        path="market-data.duckdb",
        database=None,
        readiness=SimpleNamespace(load=lambda _: record),
        load_universe_manifest_revision=lambda _: _listed("AAA", "BBB", small=small),
        source_admission_manifest=lambda **_: _listed(*NAMES),
        manifest_raw_range=lambda _: (FIRST, THROUGH),
        listing_raw_ranges=lambda _: {"aaa": (FIRST, THROUGH), "bbb": (FIRST, SHORT)},
    )
    aside = {"gap": ("BASE_FEATURE_UNAVAILABLE:mom_126_21",)}
    aside["sec"] = ("SECTOR_CLASSIFICATION_UNAVAILABLE",)
    aside |= more_aside
    panel = SimpleNamespace(
        panel_source_exclusions=lambda **_: [
            SimpleNamespace(listing_id=one, reason_codes=codes) for one, codes in aside.items()
        ]
    )
    return SimpleNamespace(
        data_issues=SimpleNamespace(market=market, panel=panel, clock=lambda: NOW),
        review=None,
        readbacks=VerifiedReadbacks(),
        todays={},
        workspace_session=SimpleNamespace(workspace=None),
        plugins=SimpleNamespace(kept_tables=lambda: [OWN]),
    )


@pytest.fixture
def held(monkeypatch):
    """The stores' own reads: a workspace with an index and one company's filings."""
    state = SimpleNamespace(
        market_reference=lambda: {"latest_session": THROUGH},
        current_sector_state=lambda _: SimpleNamespace(sector_observed_at=READ),
        sector_classifications=lambda _: {"aaa": "Technology", "bbb": "Materials"},
    )
    monkeypatch.setattr(workbench_data, "FeatureStateRepository", lambda *_, **__: state)
    monkeypatch.setattr(left_out, "market_store", lambda market: market)  # its market stands
    monkeypatch.setattr(workbench_data, "company_names", lambda *_: NAMES)
    monkeypatch.setattr(workbench_data, "former_names", lambda *_: {})
    state.written = 1
    monkeypatch.setattr(workbench_data.coverage, "written", lambda _: (state.written,))
    acted = {"aaa": SHORT, "bbb": SHORT}
    monkeypatch.setattr(workbench_data.coverage, "actions_read_through", lambda *_: acted)
    failed = {
        "NEW": ("insufficient_research_history", 1512, THROUGH),
        "ODD": ("unexplained_move", 2520, THROUGH),
    }
    monkeypatch.setattr(workbench_data.coverage, "unqualified", lambda *_: failed)
    filed = {"BBB": (3, date(2026, 12, 18)), "SOLD": (9, date(2026, 12, 21))}
    monkeypatch.setattr(workbench_data.filings, "serving", lambda: "port")
    monkeypatch.setattr(workbench_data.filings, "filed", lambda _: filed)
    return state


OWN = {"source": "mine", "kind": "prices", "whose": "prices.csv", "through": "2026-12-21"}
PREPARED = SimpleNamespace(active_manifest_revision="r", last_checked_at=CHECKED)


@pytest.mark.proves("product_host.the_data_page_says_how_far_and_how_much_each_kind_covers")
def test_each_kind_says_the_day_it_goes_to_and_the_companies_it_covers(held):
    """A company whose prices stop a day early is not counted, nor filings of one off the list."""
    read = read_workbench_data(_operations(PREPARED), {})
    assert {name: read[name] for name in ("status", "since", "through", "closed")} == {
        "status": "PREPARED",
        "since": FIRST,
        "through": THROUGH,
        "closed": date(2026, 12, 21),
    }
    assert (read["sessions"], read["late"], read["used"], read["filings"]) == (3, 3, 2, 3)
    # a day's holdings are worked out from the close of the session before it
    assert read["missing"] == {"closes": date(2026, 12, 17), "holdings": date(2026, 12, 18)}
    assert [(one["kind"], one["covered"], one["through"]) for one in read["kinds"]] == [
        ("list", 6, CHECKED.replace(tzinfo=UTC)),
        ("prices", 1, THROUGH),
        ("actions", 2, SHORT),
        ("sectors", 2, READ),
        ("filings", 1, date(2026, 12, 18)),
        ("index", None, THROUGH),
    ]


@pytest.mark.proves("product_host.the_data_page_says_how_far_and_how_much_each_kind_covers")
def test_a_company_that_is_not_used_says_what_it_misses(held):
    companies = read_workbench_data(_operations(PREPARED), {"language": ["en"]})["companies"]
    assert {one.pop("ticker"): one for one in companies} == {
        "AAA": {"name": "Alpha Works", "why": None},
        "BBB": {"name": "Beta Mills", "why": None},
        "GAP": {"name": "Gap Holdings", "why": "history"},
        "NEW": {"name": "Newly Listed", "why": "young", "years": 6.0},
        "ODD": {"name": "Odd Prices", "why": "prices"},
        "SEC": {"name": "No Sector", "why": "sector"},
    }


@pytest.mark.proves("product_host.the_data_page_says_how_far_and_how_much_each_kind_covers")
def test_a_new_company_says_how_long_it_has_traded_and_when_it_can_be_ranked(held, monkeypatch):
    """On a list that takes young companies: counted to the last close, and dated by the exchanges'
    calendar, with Christmas among the days ahead."""
    new = {"NEW": ("insufficient_research_history", 246, THROUGH)}
    monkeypatch.setattr(workbench_data.coverage, "unqualified", lambda *_: new)
    companies = read_workbench_data(_operations(PREPARED, small=True), {})["companies"]
    [told] = [one for one in companies if one["ticker"] == "NEW"]
    assert (told["why"], told["sessions"], told["ranked_from"]) == ("new", 249, date(2026, 12, 28))


@pytest.mark.proves("product_host.the_data_page_says_how_far_and_how_much_each_kind_covers")
def test_a_company_the_day_set_aside_is_not_counted_as_used(held):
    """It stands in the list in use, and the day could not judge it."""
    held.written = 7
    workspace = _operations(PREPARED, bbb=("UNEXPLAINED_RAW_MOVE",))
    read = read_workbench_data(workspace, {})
    whys = {one["ticker"]: one["why"] for one in read["companies"]}
    assert (read["used"], whys["AAA"], whys["BBB"]) == (1, None, "prices")


@pytest.mark.proves("product_host.the_data_page_says_how_far_and_how_much_each_kind_covers")
def test_an_answer_stands_until_its_stores_are_written_and_each_language_has_its_own(held):
    operations = _operations(PREPARED)
    first = read_workbench_data(operations, {"language": ["en"]})
    held.sector_classifications = lambda _: {"aaa": "Technology"}
    assert read_workbench_data(operations, {}) == first, "nothing was written, so nothing is read"
    held.written = 2
    again = read_workbench_data(operations, {"language": ["en"]})
    assert [one["covered"] for one in (first["kinds"][3], again["kinds"][3])] == [2, 1]
    read_workbench_data(operations, {"language": ["zh"]})
    assert len(operations.todays) == 3
    operations.data_issues.clock = lambda: NOW + timedelta(days=1)
    assert read_workbench_data(operations, {})["late"] > again["late"], "a session has closed since"


@pytest.mark.proves("product_host.the_data_page_says_how_far_and_how_much_each_kind_covers")
def test_what_the_workspace_does_not_hold_is_left_out_and_an_unprepared_one_says_only_that(
    held, monkeypatch
):
    monkeypatch.setattr(workbench_data.filings, "serving", lambda: None)
    held.market_reference = lambda: None
    held.current_sector_state = lambda _: None
    read = read_workbench_data(_operations(PREPARED), {})
    assert [(one["kind"], one["covered"], one["through"]) for one in read["kinds"][3:]] == [
        ("sectors", 2, None),
        ("filings", 0, None),
    ]
    assert read["filings"] == 0
    unprepared = read_workbench_data(_operations(None), {})  # a source needs no list before it
    assert unprepared == {"status": "NOT_PREPARED", "sources": [OWN]}
    for query in ({"day": ["2026-12-16"]}, {"language": ["fr"]}):
        with pytest.raises(LocalWebError):
            read_workbench_data(_operations(PREPARED), query)
