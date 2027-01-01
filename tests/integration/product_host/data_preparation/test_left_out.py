"""What a person is told of a data fault: one sentence where it changed their result, else none."""

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from alphalattice.control.product_host.data_preparation import left_out as module
from alphalattice.control.product_host.data_preparation.left_out import left_out, not_in_the_list
from alphalattice.control.product_host.maintenance.data_update import WorkspaceDataUpdateApplication
from alphalattice.control.task_control.contracts import TaskLifecycle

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


MAY_HAVE = "This update may have left out some companies. The current price issues may say more."


@pytest.mark.proves("product_host.a_data_fault_is_said_only_where_it_changed_the_result")
@pytest.mark.parametrize(
    ("binds", "began", "said"),
    [
        ([("L1", "mine")], ["ares", "pcg"], True),
        ([("L0", "mine"), ("L1", "mine")], ["ares", "pcg"], True),
        ([("L1", "mine"), ("L2", "mine")], ["ares", "pcg"], False),
        ([("L1", "mine")], ["pcg"], False),
        ([("L0", "mine")], ["ares", "pcg"], False),
        ([("L1", "another")], ["ares", "pcg"], False),
        ([("L1", None)], ["ares", "pcg"], False),
        ([], ["ares", "pcg"], False),
    ],
    ids=[
        "its-list-lacks-one-set-aside",
        "its-last-list-does",
        "it-took-the-company-in-again",
        "the-company-was-no-member-before",
        "nobody-was-set-aside",
        "another-update-made-the-list",
        "nobody-is-named-for-the-list",
        "it-made-no-list",
    ],
)
def test_an_update_says_only_that_it_may_have_left_companies_out(monkeypatch, binds, began, said):
    """It says so where the list it made active lacks a company it began with, set aside by that
    list's own admission; and names none, since the record does not prove which or why."""
    admitted = {"L0": (["ares", "pcg"], []), "L1": (["pcg"], ["ares"]), "L2": (["ares", "pcg"], [])}
    decisions = SimpleNamespace(
        admissions=lambda *, manifest_revision: [
            SimpleNamespace(
                document=json.dumps(
                    dict(
                        zip(
                            ("admitted_listing_ids", "quarantined_listing_ids"),
                            admitted[manifest_revision],
                            strict=True,
                        )
                    )
                )
            )
        ]
    )
    monkeypatch.setattr(module.world_reads, "decisions", lambda _path: decisions)
    held = SimpleNamespace(listings=[SimpleNamespace(listing_id=one) for one in began])
    market = SimpleNamespace(
        path=Path("market.duckdb"), load_universe_manifest_revision={"before": held}.__getitem__
    )
    made = [SimpleNamespace(manifest_revision=one, owner_task=owner) for one, owner in binds]

    told = module.left_out_by_update(market, made, "mine", "before")

    assert [(one["words"], one["companies"]) for one in told] == ([(MAY_HAVE, [])] if said else [])


@pytest.mark.proves("product_host.a_data_fault_is_said_only_where_it_changed_the_result")
def test_a_list_still_being_stored_does_not_refuse_an_updates_answer(monkeypatch):
    admitted = dict(admitted_listing_ids=["pcg"], quarantined_listing_ids=["ares"])
    one = SimpleNamespace(document=json.dumps(admitted))
    decisions = SimpleNamespace(admissions=lambda **_by: [one])
    monkeypatch.setattr(module.world_reads, "decisions", lambda _path: decisions)
    code = "market_data_ops.universe_manifest_publish_pending"

    def load(_revision):
        raise ValueError(code)

    market = SimpleNamespace(path=Path("market.duckdb"), load_universe_manifest_revision=load)
    made = [SimpleNamespace(manifest_revision="L1", owner_task="mine")]
    (told,) = module.left_out_by_update(market, made, "mine", "before")
    assert told["words"] == MAY_HAVE

    code = "another refusal"
    with pytest.raises(ValueError, match=code):
        module.left_out_by_update(market, made, "mine", "before")


@pytest.mark.proves("product_host.a_data_fault_is_said_only_where_it_changed_the_result")
def test_a_cancelled_update_has_left_nobody_out():
    """Its list is taken back, so whoever it had set aside is in again."""
    cancelled = SimpleNamespace(lifecycle=TaskLifecycle.CANCELLED)
    assert WorkspaceDataUpdateApplication.left_out(SimpleNamespace(), cancelled) == []


@pytest.mark.proves("product_host.a_data_fault_is_said_only_where_it_changed_the_result")
@pytest.mark.parametrize("payload", [{}, {"plan": {}}], ids=["no-plan", "a-plan-unread"])
def test_an_update_whose_plan_cannot_be_opened_still_has_a_status(payload):
    """Its status is answered without the sentence, never refused for it."""
    owner = object.__new__(WorkspaceDataUpdateApplication)
    older = SimpleNamespace(
        lifecycle=TaskLifecycle.SUCCEEDED,
        task_kind=owner.task_kind,
        input=SimpleNamespace(payload=payload),
    )
    assert owner.left_out(older) == []
