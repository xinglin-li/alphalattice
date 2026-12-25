"""A try and a factor opened on a page: the companies each holds, by their names."""

from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pyarrow as pa
import pytest

from alphalattice.control.product_host.composition import opened_things
from alphalattice.interface.local_application.web import LocalWebError

TEST_SOURCE = "src/alphalattice/control/product_host/composition/opened_things.py"

NEWEST = date(2026, 12, 22)
VALUES = {f"l{n:02}": float(n) for n in range(14)} | {"l03": None, "l06": 5.0}


class _State:
    """The kept values of one factor, to the newest day it was worked out for."""

    days = (NEWEST - timedelta(days=1), NEWEST)

    def __init__(self, *_store: object, **_with: object) -> None: ...

    def feature_sessions(self, *, start: date, end: date, **_of: object) -> list[date]:
        return [day for day in self.days if start <= day <= end]

    def feature_rows(self, *, factor_ids: tuple[str], start: date, end: date, **_of: object):
        assert start == end == NEWEST
        return pa.table({"listing_id": list(VALUES), factor_ids[0]: list(VALUES.values())})

    def sector_classifications(self, _listings: tuple[str, ...]) -> dict[str, str]:
        return {"l13": "Technology"}


@pytest.fixture
def host(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """A Host over fourteen companies, its stores by what they answer."""
    listings = [SimpleNamespace(listing_id=one, symbol=one.upper()) for one in VALUES]
    market = SimpleNamespace(
        database=None,
        readiness=SimpleNamespace(load=lambda _: SimpleNamespace(active_manifest_revision="r")),
        load_universe_manifest_revision=lambda _: SimpleNamespace(listings=listings),
        manifest_raw_range=lambda _: (date(2016, 12, 22), NEWEST + timedelta(days=1)),
    )
    catalog = SimpleNamespace(
        factor_ids=("mom",),
        factors=(SimpleNamespace(factor_id="mom", formula="close / close[21] - 1"),),
        binding=SimpleNamespace(catalog_hash="h"),
    )
    monkeypatch.setattr(opened_things, "FeatureStateRepository", _State)
    monkeypatch.setattr(opened_things, "workspace_feature_catalog", lambda _: catalog)
    monkeypatch.setattr(opened_things, "company_names", lambda *_: {})
    monkeypatch.setattr(
        opened_things,
        "page_companies",
        lambda rows, *_: {one["name"]: "The " + one["name"] for one in rows},
    )
    return SimpleNamespace(
        workspace_session=SimpleNamespace(workspace=Path()),
        data_issues=SimpleNamespace(market=market),
        review=None,
    )


@pytest.mark.proves("product_host.an_opened_try_or_factor_names_its_companies")
def test_a_factor_names_ten_companies_at_each_end_of_its_newest_day(host: SimpleNamespace) -> None:
    """One with no value stands at neither end and is not counted; two alike stand by their ids."""
    said = opened_things.read_workbench_factor(host, {"factor": ["mom"]})

    assert (said["status"], said["session"], said["companies"]) == ("FACTOR", "2026-12-22", 13)
    assert said["formula"] == "close / close[21] - 1"
    lowest = [one["ticker"] for one in said["lowest"]]
    assert lowest == ["L00", "L01", "L02", "L04", "L05", "L06", "L07", "L08", "L09", "L10"]
    assert [one["ticker"] for one in said["highest"]][:3] == ["L13", "L12", "L11"]
    assert len(said["highest"]) == 10
    assert said["highest"][:2] == [
        {"ticker": "L13", "name": "The L13", "sector": "Technology", "value": 13.0},
        {"ticker": "L12", "name": "The L12", "sector": None, "value": 12.0},
    ]


@pytest.mark.proves("product_host.an_opened_try_or_factor_names_its_companies")
@pytest.mark.parametrize("missing", ["workspace", "list", "prices", "days"])
def test_a_factor_with_no_value_here_still_says_how_it_is_worked_out(
    host: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    market = host.data_issues.market
    if missing == "days":
        monkeypatch.setattr(_State, "days", (NEWEST - timedelta(days=60),))
    elif missing == "prices":
        market.manifest_raw_range = lambda _: None
    else:
        kept = SimpleNamespace(active_manifest_revision=None) if missing == "list" else None
        market.readiness.load = lambda _: kept

    said = opened_things.read_workbench_factor(host, {"factor": ["mom"]})

    assert said == {"status": "NO_VALUES", "factor": "mom", "formula": "close / close[21] - 1"}


@pytest.mark.proves("product_host.an_opened_try_or_factor_names_its_companies")
@pytest.mark.parametrize(
    ("query", "code"),
    [
        ({"factor": ["gone"]}, "local_web.query_parameter_invalid:factor"),
        ({"factor": ["mom"], "day": ["2026-12-22"]}, "workbench.query_field_unknown"),
    ],
    ids=["a factor nobody keeps", "a field it does not take"],
)
def test_a_factor_nobody_keeps_is_refused_by_name(
    host: SimpleNamespace, query: dict[str, list[str]], code: str
) -> None:
    with pytest.raises(LocalWebError, match=code):
        opened_things.read_workbench_factor(host, query)


@pytest.mark.proves("product_host.an_opened_try_or_factor_names_its_companies")
def test_the_last_book_of_a_try_says_each_company_by_its_name(
    host: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = [
        {"listing_id": "l13", "ticker": "L13", "weight": 0.6},
        {"listing_id": "l00", "ticker": "L00", "weight": 0.4},
    ]
    answers = {"kept": {"status": "TRY", "last_book": {"names": held}}, "gone": {"status": "NO"}}
    monkeypatch.setattr(opened_things, "read_opened_try", lambda query, _: answers[query["trial"]])

    kept = opened_things.read_workbench_try(host, {"trial": "kept"})

    assert [(one["name"], one["sector"], one["weight"]) for one in kept["last_book"]["names"]] == [
        ("The L13", "Technology", 0.6),
        ("The L00", None, 0.4),
    ]
    assert opened_things.read_workbench_try(host, {"trial": "gone"}) == {"status": "NO"}
