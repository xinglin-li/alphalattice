"""A company opened from a day of a book: its days there, and what its prices say beside them."""

import json
from dataclasses import replace
from datetime import date
from functools import partial
from types import SimpleNamespace
from uuid import UUID

import numpy as np
import pytest

from alphalattice.control.product_host.composition import (
    committee,
    company_days,
    company_prices,
    day_facts,
    workbench_review,
)
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    portfolio_update_positions,
)
from alphalattice.protocols.plugin_contract.readers import Course, NotHeld
from alphalattice.tools.look import work as look
from tests.integration.portfolio_strategy_lab.test_updated_recommendation_review import (
    seed_update,
)
from tests.portfolio_strategy_lab.activation_review_support import (
    activation_review_host,
    daily_inputs,
)
from tests.portfolio_strategy_lab.host_requests import _json

TEST_SOURCE = "src/alphalattice/control/product_host/composition/company_days.py"

COMPANY, COMPANIES = "/api/workbench/company?company=", "/api/workbench/companies?"
ZH = COMPANIES + "language=zh"
LEFT_OUT = [
    {
        "message": "data.left_out.not_chosen",
        "why": "data.left_out.prices",
        "symbols": ["PCG", "KDP"],
    }
]


def _by_ticker(today):
    return {one["ticker"]: one for one in today["holdings"]}


def _executed(live, saved):
    """Each session a saved book's replay formed a day on, and the shares it held then."""
    application = live.operations.application
    ledger, manifest = application.ledger, application.pipeline.find_for_task(UUID(saved))
    execution = ledger.load_execution(
        ledger.load_result(manifest.result_hash).execution_ledger_hash
    )
    lane = ledger.load_lane(
        category="executed-weights", content_hash=execution.executed_weights_hash
    )
    held = np.frombuffer(lane, "<f8").reshape(execution.executed_weights_shape)
    return execution.formation_sessions, execution.ordered_listing_ids, held


def _column(days, company):
    """One company of a book's days, over all of them."""
    return days.company(days.column(company), company_days.SPAN)


@pytest.mark.proves("product_host.a_company_opens_on_its_own_days_in_a_book")
def test_a_company_opens_on_the_shares_its_book_sealed(tmp_path, monkeypatch):
    """A saved book run forward three days: each held day says what its own update sealed, each day
    before them what the replay executed, and a session of the replay opens on the same shares."""
    built, read = [], company_prices.list_prices
    monkeypatch.setattr(company_days, "list_prices", lambda *a: built.append(a) or read(*a))
    made, tell = [], company_days.BookDays.company
    monkeypatch.setattr(company_days.BookDays, "company", lambda *a: made.append(a[0]) or tell(*a))
    chosen, choose = [], day_facts.day_chosen
    monkeypatch.setattr(day_facts, "day_chosen", lambda *a: chosen.append(a) or choose(*a))
    with activation_review_host(tmp_path / "workspace") as book:
        live, n = book.live, daily_inputs(book)
        service = SimpleNamespace(
            session=live,
            registry=live.operations.workspace_session.task_control_registry,
            get=partial(_json, live),
        )
        published, sealed = (), {}
        for day in range(3):
            value, _ = seed_update(
                service, n, previous=published[-1] if published else None, day=day
            )
            published = (*published, value)
            told = portfolio_update_positions(value, published)
            sealed[told.schedule.entry_session.isoformat()] = told
        asked: list[dict[str, object]] = []
        monkeypatch.setattr(
            type(live.operations.data_issues),
            "left_out",
            lambda _owner, session, **of: asked.append({"session": session} | of) or LEFT_OUT,
        )
        _json(live, "/api/workbench/today?language=zh")
        (kept_out,) = _json(live, ZH)["left_out"]
        tongues = [asked[-1] for asked in live.operations.todays if asked[0] != "facts"]
        assert tongues == ["zh"], "the day is picked as its page has it, and composed once"
        today, cards = _json(live, "/api/workbench/today"), _json(live, COMPANIES)
        assert "left_out" not in today and not cards["left_out"][1:]
        assert cards["left_out"][0]["tickers"] == ["PCG", "KDP"]
        assert cards["left_out"][0]["words"].endswith("could not be confirmed: PCG, KDP.")
        (of,) = asked  # read once, with the day's companies, and never for the first screen
        held = {ticker for ticker, one in _by_ticker(today).items() if one["move"] != "exited"}
        assert (of["session"], of["held"]) == (told.schedule.formation_session, held)
        assert of["sold"] == {one["ticker"] for one in today["holdings"]} - held
        assert "PCG、KDP" in kept_out["words"]
        rows = _by_ticker(today)
        assert {one["ticker"]: (one["before"], one["now"]) for one in cards["rows"]} == {
            ticker: tuple(float(one[side].removesuffix("%") or 0) for side in ("before", "now"))
            for ticker, one in rows.items()
        }
        at, shown = n.checkpoint.listing_labels.index, made[-1]
        for ticker, row in rows.items():
            one = _column(shown, ticker)
            assert one.lived == min(sealed)
            weights = dict(zip(one.days, one.weight, strict=True))
            assert {day: weights[day] for day in sealed} == pytest.approx(
                {day: told.weights[at(ticker)] for day, told in sealed.items()}, abs=1e-6
            )
            assert (one.weight[-1] == 0.0, one.before[-1] == 0.0) == (
                row["move"] == "exited",
                row["move"] == "opened",
            )
            assert _json(live, COMPANY + ticker)["days"] == one.days
        saved = today["book_task_id"]
        whole = _json(live, f"/api/workbench/portfolio?task_id={saved}&performance=latest")
        risk = whole["forward_holdings"]["date_risk"]
        assert cards["risk"] == {"why": risk["reason"]}, risk
        sessions, listings, held = _executed(live, saved)
        listing = max(range(len(listings)), key=lambda one: held[-2, one])
        executed = held[:, listing].tolist()  # held from the next session on
        one = _column(shown, listings[listing])
        before = [w for day, w in zip(one.days, one.weight, strict=True) if day < min(sealed)]
        assert before == pytest.approx(executed, abs=1e-6)
        # every company of the day, and all its rows, are one read, by the choice Home made
        assert (len(built), len(chosen)) == (1, 1)
        told = [one["date"] for one in cards["moves"]]
        assert told == sorted(told, reverse=True) and told[0] == today["date"]
        did = {kind: today["counts"][kind] for kind in ("opened", "increased", "reduced", "exited")}
        assert {kind: cards["moves"][0][kind] for kind in did} == did
        assert cards["moves"][0]["turnover"] == today["moved"]["turnover"]
        # the index has no price on a session in between, and none after it
        priced = lambda _workspace: (*sessions[-9:-5], *sessions[-4:-2])
        monkeypatch.setattr(company_days, "index_sessions", priced)
        then = _json(live, f"{COMPANY}{listings[listing]}&book={saved}&date={sessions[-1]}")
        assert then["days"] == [day.isoformat() for day in sessions[1:]]
        assert then["date"] == sessions[-1].isoformat() and "lived" not in then
        replayed = _column(made[-1], listings[listing])
        assert replayed.weight == pytest.approx(executed[:-1], abs=1e-6)
        assert replayed.formed[-1] == sessions[-2].isoformat()
        assert _json(live, COMPANY + "NONE")["status"] == "NO_COMPANY"
        assert _json(live, f"{COMPANY}{listings[listing]}&filed=2010-01-04").get("filed") is None
        last = live.operations  # the replay alone, on the last of its days when none is named
        book_days = company_days._replayed(last, UUID(saved), None)
        assert book_days.day == max(book_days.rows) > sessions[-1] and book_days.lived is None
        # the book's own page, kept, says what its read says, with the forward one or without
        for performance in (None, "latest"):
            request = PortfolioResearchOperationRequest(
                operation="PORTFOLIO_READBACK", task_id=UUID(saved), performance=performance
            )
            path = f"/api/workbench/portfolio?task_id={saved}"
            page = _json(live, path + (f"&performance={performance}" if performance else ""))
            page.pop("presentation", None)
            assert page == json.loads(json.dumps(last.execute(request)))
        # A saved book opened under an earlier publication lends none of its final-day rows.
        old_day = min(sealed)
        old = _json(live, f"/api/workbench/today?date={old_day}&book={saved}")
        selector = old["selector"]
        update, publication = selector["update_task_id"], selector["update_publication_hash"]
        exact = f"book={saved}&update={update}&update_publication_hash={publication}"
        exact_cards = _json(live, COMPANIES + exact)
        assert exact_cards["date"] == old["date"] != today["date"]
        assert {row["ticker"]: row["now"] for row in exact_cards["rows"]} == {
            ticker: float(row["now"].removesuffix("%") or 0)
            for ticker, row in _by_ticker(old).items()
        }
        ticker = next(iter(_by_ticker(old)))
        assert _json(live, f"{COMPANY}{ticker}&{exact}")["date"] == old["date"]
        forward = _json(
            live,
            f"/api/workbench/portfolio?task_id={saved}&performance=latest"
            f"&update_task_id={update}&update_publication_hash={publication}",
        )["forward_holdings"]
        assert forward["reading_publication_hash"] == publication
        assert forward["entry_session"] == old["date"]
        named_update = _json(
            live, f"/api/portfolio-update?task_id={update}&update_publication_hash={publication}"
        )
        assert named_update["review_selector"] == selector
        # a reviewed day's company has what its review found, by the review's own read
        ticker, asked = next(iter(rows)), []
        found = {"accession": "0001-26-1", "form": "10-K", "said": "A tax dispute."}
        monkeypatch.setattr(
            workbench_review,
            "workbench_review",
            lambda _host, *named: (
                asked.append(named)
                or {
                    "holdings": [{"ticker": ticker, "entity": "one", "found": []}],
                    "risks": [{"tickers": [ticker], "title": found["said"], "passages": ["s"]}],
                    "filings": {
                        "one": [
                            {**found, "filed": None, "address": None, "unread": None}
                            | {"passages": [{"id": "s"}]}
                        ]
                    },
                    "turns": {},
                }
            ),
        )
        assert not {"filings", "stances"} & _json(live, COMPANY + ticker).keys() and not asked
        home, reviewed = type(last).today, {"reviewed": {"publication": "the review"}}
        monkeypatch.setattr(type(last), "today", lambda *a: {**home(*a), **reviewed})
        one = _json(live, COMPANY + ticker)
        assert one["filings"] == [found] and "stances" not in one
        ((selector, publication, _language),) = asked
        assert (selector.request_fields(), publication) == (today["selector"], "the review")
        gone = _json(live, f"{COMPANIES}book={saved}&date=2020-01-02")
        assert gone == {"status": "NO_BOOK", "date": "2020-01-02"}


def _book_host(workspace, lines, manifest):
    return SimpleNamespace(
        _research_history=lambda: SimpleNamespace(
            listing=lambda limit: {"entries": lines, "blocked_entries": []}
        ),
        workspace_session=SimpleNamespace(workspace=workspace),
        manifests=SimpleNamespace(current=manifest),
        goals=SimpleNamespace(store=None),
        dispatcher=SimpleNamespace(clock=lambda: None),
    )


@pytest.mark.proves("product_host.a_books_page_is_read_again_only_when_it_can_change")
def test_a_books_page_is_read_again_only_when_it_can_have_changed(tmp_path, monkeypatch):
    """Any state it says something of is told apart without a read; what shows no update, and
    every one while an update is under way, is read each time."""
    update = {"kind": "CONTINUOUS_UPDATE", "status": "SUCCEEDED", "entry_id": "update:1"}
    lines, manifest = [update], SimpleNamespace(manifest_hash="first")
    host, reads, standing = _book_host(tmp_path, lines, manifest), [], {"stage": "DEBATE"}
    floor = SimpleNamespace(opened={"selector": "the book"})
    monkeypatch.setattr(committee, "floor_of", lambda _store, _task: floor)
    monkeypatch.setattr(committee, "context", lambda _floor, _now: dict(standing))

    def read():
        reads.append(1)
        shown = {"reading_task_id": "one", "review_selector": "the book"}
        return {"forward_holdings": {**shown, "committee_context": dict(standing)}}

    def asked(read=read, book="book"):
        """How many reads an ask took, and an ask after it."""
        before = len(reads)
        first = company_days.kept_portfolio(host, (book,), read)
        once = len(reads)
        assert company_days.kept_portfolio(host, (book,), read) == first
        return once - before, len(reads) - once

    assert asked() == (1, 0)
    assert asked(book="another") == (1, 0)
    lines.append({"kind": "CRO_REVIEW", "status": "HISTORICAL_REVIEW", "entry_id": "review:1"})
    assert asked() == (1, 0)
    lines.append({"kind": "RESEARCH", "status": "RUNNING", "entry_id": "task:2"})
    assert asked() == (0, 0)  # another work's own line says nothing of it
    standing["stage"] = "CLOSED"
    assert asked() == (1, 0)
    manifest.manifest_hash = "second"
    assert asked() == (1, 0)
    monkeypatch.setattr(
        company_days, "MarketDataRepository", lambda _at: SimpleNamespace(path=prices)
    )
    prices = tmp_path / "prices"
    prices.write_bytes(b"a price corrected")
    assert asked() == (1, 0)
    lines.append({**update, "status": "RUNNING", "entry_id": "task:3"})
    assert asked() == (1, 1)
    lines[:] = []
    for answer in ({"forward_holdings": {"available": False}}, {"status": "REFUSED"}):
        assert asked(lambda answer=answer: reads.append(1) or answer) == (1, 1)


DAYS = [date.fromordinal(date(2025, 1, 1).toordinal() + n) for n in range(300)]


def _priced(level, *, traded=2.0, dividend=0.0, missing=()):
    kept = [at for at in range(len(level)) if at not in missing]
    closes = np.asarray(level, dtype=float)[kept]
    dividends = np.zeros(len(kept))
    dividends[-1] = dividend
    return SimpleNamespace(
        sessions=np.array([DAYS[at] for at in kept]),
        total_return=closes,
        close_split_adjusted=closes,
        open_split_adjusted=closes - 1.0,
        volume_split_adjusted=np.full(len(kept), traded),
        dividends=dividends,
    )


@pytest.fixture
def prices(monkeypatch):
    """Five companies and the index on 300 days, the last without a price yet."""
    wave = 100 + 10 * np.sin(np.arange(299) / 5)
    found = {
        "a": _priced(wave),
        "alike": _priced(2 * wave),
        "other": _priced(100 + 10 * np.cos(np.arange(299) / 3)),
        "young": _priced(wave, missing=range(280)),
        "fund": _priced(np.linspace(100, 200, 299)),
    }
    monkeypatch.setattr(company_prices, "index_listing", lambda _workspace: "fund")
    monkeypatch.setattr(company_prices, "listing_prices", lambda *_asked, asked_for: found)
    listings = ("a", "alike", "other", "young", "gone")
    entered = [DAYS[290], None, None, DAYS[299], None]
    held = np.array([True, True, True, True, False])
    return company_prices.list_prices(None, listings, DAYS, DAYS[298], entered, held)


@pytest.mark.proves("product_host.a_company_opens_on_its_own_days_in_a_book")
def test_what_a_company_came_to_ends_at_its_last_price(prices):
    """It and its industry over its own last sessions; the index to the last day both have by its
    ends, which are told where they are others."""
    close = prices.close
    assert np.isnan(close[-1]).all() and np.isnan(close[:, 4]).all()
    company, alike, index, over = prices.came(0, [0, 1, 2, 4], 63)
    assert company == pytest.approx(close[298, 0] / close[235, 0] - 1)
    each = [close[298, at] / close[235, at] - 1 for at in (0, 1, 2)]
    assert alike == pytest.approx(np.mean(each))  # one without prices is not counted
    assert index == pytest.approx(prices.index[298] / prices.index[235] - 1) and over is None
    assert prices.came(0, [], 21)[1] is None
    index_late = replace(prices, index=np.r_[prices.index[:298], np.nan, np.nan])
    *late, over = index_late.came(0, [0], 21)  # its exchange was closed on the company's last day
    assert late == pytest.approx(
        [*[close[298, 0] / close[277, 0] - 1] * 2, prices.index[297] / prices.index[277] - 1]
    )
    assert over == (277, 297)
    closed = prices.index.copy()
    closed[290] = np.nan  # the index's exchange was closed on a day the company's own was open
    assert replace(prices, index=closed).came(0, [0], 21) == prices.came(0, [0], 21)
    alone = replace(prices, index=np.full(300, np.nan)).came(0, [0], 21)
    assert alone[0] == pytest.approx(close[298, 0] / close[277, 0] - 1) and alone[2] is None
    assert prices.came(4, [0], 21) == (None, None, None, None)
    assert prices.came(3, [3], 252)[0] is None  # it is not that old


@pytest.mark.proves("product_host.a_company_opens_on_its_own_days_in_a_book")
def test_what_a_company_came_to_since_a_filing_counts_from_the_close_before_it(prices):
    """Over the company's own days, and the index's to the last both have; nothing before a close
    has followed."""
    close, index = prices.close, prices.index
    own, beside, sessions, over = prices.came_after(0, 290)
    assert own == pytest.approx(close[298, 0] / close[289, 0] - 1)
    assert (beside, sessions, over) == (pytest.approx(index[298] / index[289] - 1), 9, None)
    late = replace(prices, index=np.r_[index[:298], np.nan, np.nan]).came_after(0, 290)
    assert late == (own, pytest.approx(index[297] / index[289] - 1), 9, (289, 297))
    nothing = (None, None, 0, None)
    assert prices.came_after(0, 299) == nothing  # its day's close is not in
    assert prices.came_after(0, 0) == prices.came_after(4, 290) == nothing
    late = prices.came_after(3, 100)  # a young company has no close before that day
    assert late == nothing


@pytest.mark.proves("product_host.a_company_opens_on_its_own_days_in_a_book")
def test_what_a_holding_came_to_counts_from_the_open_it_was_entered_at(prices):
    """One whose first day is not over came to nothing yet."""
    close = prices.close
    assert prices.opened[290, 0] == pytest.approx(close[290, 0] - 1, rel=1e-6)
    assert prices.since[0] == pytest.approx(close[298, 0] / prices.opened[290, 0] - 1, rel=1e-6)
    assert np.isnan(prices.opened[-1]).all() and prices.opened.shape == close.shape
    assert np.isnan(prices.since[1:]).all()  # not held, or its first day is not over
    assert prices.traded[0] == pytest.approx(2 * close[279:299, 0].mean(), rel=1e-6)


@pytest.mark.proves("product_host.a_company_opens_on_its_own_days_in_a_book")
def test_a_companys_swings_and_ties_need_a_whole_year_of_prices(prices):
    """A young company has neither, and is tied to none."""
    volatility, fall = prices.swings(0)
    year = prices.close[46:299, 0].astype(float)
    assert volatility == pytest.approx(np.std(year[1:] / year[:-1] - 1, ddof=1) * 252**0.5)
    assert fall == pytest.approx((1 - year / np.maximum.accumulate(year)).max())
    assert prices.swings(3) == prices.swings(4) == (None, None)
    assert prices.closest[0][0] == 1 and prices.closest[1][0] == 0
    assert 3 not in prices.closest


@pytest.mark.proves("product_host.a_company_opens_on_its_own_days_in_a_book")
def test_a_holding_is_counted_from_its_last_entry_and_one_let_go_until_then():
    """Held throughout, entered again, let go on the last day, let go before it, and never held."""
    held = np.array([[1, 1, 0, 1, 0], [1, 0, 1, 1, 0], [1, 1, 1, 0, 0], [1, 1, 0, 0, 0]], float)
    counted, replayed, begun = company_days._running(held, np.array([True, True, False, False]))
    assert counted.tolist() == [4, 2, 2, 0, 0]
    assert replayed.tolist() == [2, 0, 1, 0, 0]
    assert begun.tolist() == [0, 2, 1, -1, -1]


@pytest.mark.proves("product_host.a_company_opens_on_its_own_days_in_a_book")
@pytest.mark.parametrize(
    ("read", "query", "refused"),
    [
        ("read_workbench_company", {}, "local_web.query_parameter_invalid:company"),
        ("read_workbench_companies", {"company": ["URI"]}, "workbench.query_field_unknown"),
        ("read_workbench_companies", {"date": ["x"]}, "local_web.query_parameter_invalid:date"),
        (
            "read_workbench_company",
            {"company": ["URI"], "filed": ["x"]},
            "local_web.query_parameter_invalid:filed",
        ),
    ],
    ids=["no company", "a company of all", "no date", "no filing's day"],
)
def test_a_company_it_cannot_read_is_refused_by_name(read, query, refused):
    """A read names its company, or takes them all, on a day it can read."""
    with pytest.raises(LocalWebError, match=refused):
        getattr(company_days, read)(SimpleNamespace(), query)


@pytest.mark.proves("product_host.a_company_swings_the_same_on_its_page_and_in_a_tool")
@pytest.mark.parametrize("missing", [None, 200], ids=["a whole year", "a session without a price"])
def test_an_opened_company_and_a_look_at_it_say_one_swing_and_one_fall(prices, missing):
    """Both from the same closes, the last 252 sessions here; the page holds its own in 32 bits. A
    year with a session missing gives neither, since a return over two sessions is not a day's."""
    closes = 100 + 10 * np.sin(np.arange(299) / 5)
    if missing is not None:
        closes[missing] = np.nan
        close = prices.close.copy()
        close[missing, 0] = np.nan
        prices = replace(prices, close=close)
    days = np.array(DAYS[:299], dtype="datetime64[D]")
    course = Course("A", "SHARE", "A", "CLOSE", days, closes[:, None], closes, price=closes)

    def book_now():
        raise NotHeld("analysis.nothing_at_work")

    told = look.answer(
        names=["A"],
        say=lambda key, **_: key,
        courses=lambda _names: (course,),
        book_now=book_now,
        last_filings=lambda _symbol: (),
        since=DAYS[250].isoformat(),
    )
    figures = told.subjects[0].figures
    swing, fall = prices.swings(0)
    if missing is not None:
        assert (swing, fall) == (None, None)
        assert {"volatility_annualized", "deepest_fall"} == {
            one.figure for one in told.lacks if one.needs == "253 sessions in a row"
        }
        assert not {"volatility_annualized", "deepest_fall"} & set(figures)
        return
    assert figures["volatility_annualized"].value == pytest.approx(swing, abs=1e-6)
    assert abs(figures["deepest_fall"].value) == pytest.approx(abs(fall), abs=1e-6)
