"""What a person is told of a data fault: one sentence where it changed their result, else none."""

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from alphalattice.control.product_host.data_preparation import left_out as module
from alphalattice.control.product_host.data_preparation.left_out import left_out, not_in_the_list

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


@pytest.mark.proves("product_host.a_company_missing_from_a_list_is_named_with_why")
def test_each_company_a_list_lacks_is_named_with_what_stopped_it():
    """No prices only where that was the answer, and a check of ours by what it found."""
    short = "insufficient_research_history"
    found = not_in_the_list(
        [
            ("0700.HK", "FEATURE_READY", (), None),
            ("0011.HK", "RAW_FAILED", (), "data.empty_payload"),
            ("0001.HK", "RAW_FAILED", (), "data.provider_timeout"),
            ("0002.HK", "RAW_FAILED", (), "data.adjusted_close_unavailable"),
            ("0316.HK", "RAW_FAILED", (), "data.sanitizer.invalid_ohlc"),
            ("0006.HK", "RAW_FAILED", (), "data.sanitizer.invalid_ohlc"),
            ("0005.HK", "RAW_FAILED", (), "data.sentinel.bar_session_not_trading"),
            ("0003.HK", "RAW_FAILED", (), "data.sanitizer.corrupted_payload"),
            ("3690.HK", "QUALITY_INELIGIBLE", (short,), None),
            ("9618.HK", "QUALITY_INELIGIBLE", (short, "missing_sessions"), None),
        ]
    )
    because = "Not in the list because"
    assert {one["words"] for one in found} == {
        f"{because} the price source gave no prices: 0011.HK.",
        f"{because} the price source did not answer in time: 0001.HK.",
        f"{because} no usable prices could be read: 0002.HK.",
        f"{because} a day's open or close stood outside that day's high and low: 0006.HK, 0316.HK.",
        f"{because} a price stood on a day the exchange was closed: 0005.HK.",
        f"{because} what came does not agree with itself: 0003.HK.",
        f"{because} the price history is too short: 3690.HK.",
        f"{because} the recorded prices could not be confirmed: 9618.HK.",
    }


@pytest.mark.proves("product_host.a_data_fault_is_said_only_where_it_changed_the_result")
def test_an_update_names_each_company_it_set_aside_and_no_other(monkeypatch):
    """Of a company aside before it, one it took in again and one another update set aside, it says
    nothing; an update that set none aside reads no list. While the list is being stored it says
    that one was left out, and any other refusal of the list stands."""
    began, ended = (datetime(2026, 12, 30, hour, tzinfo=UTC) for hour in (20, 21))
    before, during, after = (began + timedelta(minutes=one) for one in (-90, 30, 90))

    def aside(symbol, at, *, cleared=None, reasons=PRICES):
        us = [None if one is None else int(one.timestamp() * 1_000_000) for one in (at, cleared)]
        return SimpleNamespace(
            listing_id=symbol.lower(),
            reasons=json.dumps(reasons),
            created_us=us[0],
            cleared_us=us[1],
        )

    rows = [
        aside("PCG", before),
        aside("ARES", during),
        aside("GL", before, cleared=during, reasons=HISTORY),
        aside("GL", during),
        aside("APA", during, cleared=after),
        aside("ZTS", after),
    ]
    decisions = SimpleNamespace(set_aside=lambda **_by: rows)
    monkeypatch.setattr(module.world_reads, "decisions", lambda _path: decisions)
    roster = SimpleNamespace(
        listings=[SimpleNamespace(listing_id=s.lower(), symbol=s) for s in ("PCG", "ARES", "ZTS")]
    )
    market = SimpleNamespace(
        path=Path(f"{uuid4()}.duckdb"),
        readiness=SimpleNamespace(load=lambda _: SimpleNamespace(active_manifest_revision="r")),
        load_universe_manifest_revision=lambda _: roster,
        source_admission_manifest=lambda **_: None,
    )

    def told(first, last, names=dict):
        return module.left_out_by_update(market, names, first, last)

    (said,) = told(began, ended, lambda: {"ARES": "Ares Management"})
    assert (said["done"], said["symbols"]) == ("LEFT_OUT_BY_UPDATE", ["ARES"])
    assert said["words"] == (
        "Left out by this update because the recorded prices could not be confirmed: "
        "Ares Management."
    )
    assert [one["symbols"] for one in told(began, None)] == [["ARES", "ZTS"]]
    asked = []
    assert told(ended + timedelta(hours=2), None, lambda: asked.append("names")) == []
    assert asked == []

    def being_stored():
        raise ValueError("market_data_ops.universe_manifest_publish_pending")

    (waits,) = told(began, ended, being_stored)
    assert waits["message"] == "data.left_out.names_being_stored" and waits["symbols"] == []

    def unreadable():
        raise ValueError("another refusal")

    with pytest.raises(ValueError, match="another refusal"):
        told(began, ended, unreadable)
