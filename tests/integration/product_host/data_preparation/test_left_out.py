"""What a person is told of a data fault: one sentence where it changed their result, else none."""

from datetime import date
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from alphalattice.control.product_host.data_preparation.left_out import left_out

TEST_SOURCE = "src/alphalattice/control/product_host/data_preparation/left_out.py"
NAMES = {"PCG": "PG&E Corporation", "APA": "APA Corporation", "GL": "Globe Life"}
PRICES = ("UNEXPLAINED_RAW_MOVE",)
HISTORY = ("BASE_FEATURE_UNAVAILABLE:mom_126_21",)
SECTOR = ("SECTOR_CLASSIFICATION_UNAVAILABLE",)
SESSION = date(2026, 12, 23)


def _said(aside, *, names=NAMES, **books):
    """The sentences of a session whose Panel set these symbols aside, each by its reasons."""
    roster = SimpleNamespace(
        listings=[SimpleNamespace(listing_id=s.lower(), symbol=s) for s in (*NAMES, "GONE")],
        profile=SimpleNamespace(market_profile_id="us-current-index-research"),
    )
    market = SimpleNamespace(
        path=Path(f"{uuid4()}.duckdb"),  # each its own store, written by no one
        readiness=SimpleNamespace(load=lambda _: SimpleNamespace(active_manifest_revision="r")),
        load_universe_manifest_revision=lambda _: roster,
        source_admission_manifest=lambda **_: None,
    )

    def excluded(*, market_profile_id, sessions, listing_ids):
        assert sessions == (SESSION,)
        return [
            SimpleNamespace(listing_id=symbol.lower(), reason_codes=reasons)
            for symbol, reasons in aside.items()
            if symbol.lower() in listing_ids
        ]

    rows = left_out(
        market, SimpleNamespace(panel_source_exclusions=excluded), names, SESSION, **books
    )
    return [(row["done"], row["symbols"], row["words"]) for row in rows]


@pytest.mark.proves("product_host.a_data_fault_is_said_only_where_it_changed_the_result")
def test_a_session_whose_companies_were_all_judged_says_nothing():
    assert _said({}) == []


@pytest.mark.proves("product_host.a_data_fault_is_said_only_where_it_changed_the_result")
def test_a_fault_that_empties_a_position_is_said_first_and_by_the_companys_name():
    """The same fault is a sale, a holding kept unjudged or a company not chosen, each once."""
    aside = {"GL": HISTORY, "PCG": PRICES, "APA": PRICES}
    assert _said(aside, sold={"PCG"}, held={"APA"}) == [
        (
            "SOLD",
            ["PCG"],
            "Exited because the recorded prices could not be confirmed: PG&E Corporation.",
        ),
        (
            "KEPT",
            ["APA"],
            "Held without reassessment because the recorded prices could not be "
            "confirmed: APA Corporation.",
        ),
        (
            "LEFT_OUT",
            ["GL"],
            "Not evaluated because the price history is incomplete: Globe Life.",
        ),
    ]


@pytest.mark.proves("product_host.a_data_fault_is_said_only_where_it_changed_the_result")
def test_companies_of_one_fault_share_a_sentence_and_no_code_is_said():
    """However many it set aside, one sentence names them; a company that left the index is none
    of the choice, so it is not said."""
    ((done, symbols, words),) = _said({"PCG": SECTOR, "GL": SECTOR, "GONE": SECTOR})
    assert (done, symbols) == ("LEFT_OUT", ["GL", "PCG"])
    assert words.endswith(": Globe Life, PG&E Corporation.")
    assert "_" not in words and "GONE" not in words


@pytest.mark.proves("product_host.a_data_fault_is_said_only_where_it_changed_the_result")
def test_with_no_recorded_name_the_symbol_is_said():
    assert [row[:2] for row in _said({"GONE": PRICES}, names={})] == [("LEFT_OUT", ["GONE"])]


@pytest.mark.proves("product_host.a_data_fault_is_said_only_where_it_changed_the_result")
def test_a_session_is_asked_of_its_stores_once_until_one_is_written(tmp_path):
    asked, store = [], tmp_path / "market-data.duckdb"
    roster = SimpleNamespace(
        listings=[SimpleNamespace(listing_id="pcg", symbol="PCG")],
        profile=SimpleNamespace(market_profile_id="us-current-index-research"),
    )
    market = SimpleNamespace(
        path=store,
        readiness=SimpleNamespace(load=lambda _: SimpleNamespace(active_manifest_revision="r")),
        load_universe_manifest_revision=lambda _: roster,
        source_admission_manifest=lambda **_: None,
    )
    row = SimpleNamespace(listing_id="pcg", reason_codes=PRICES)
    panel = SimpleNamespace(panel_source_exclusions=lambda **_: asked.append("panel") or [row])
    store.write_bytes(b"one")
    first = left_out(market, panel, NAMES, SESSION)
    assert left_out(market, panel, NAMES, SESSION) == first and len(asked) == 1
    Path(f"{store}.wal").write_bytes(b"a write not yet folded into the store")
    left_out(market, panel, NAMES, SESSION)
    left_out(market, panel, NAMES, date(2026, 12, 24))
    assert len(asked) == 3
