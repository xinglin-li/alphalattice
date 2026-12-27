"""A tool's answer that stands with a dated update is worked out once and kept with the day."""

from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import UTC, date, datetime
from types import SimpleNamespace
from uuid import uuid4

import numpy as np
import pytest

from alphalattice.capabilities.data.calendar import exchange_calendar
from alphalattice.control.product_host.composition import kept_forecasts, tool_calls
from alphalattice.control.product_host.composition.operation_route_families import (
    WorkspaceOperationCall,
)
from alphalattice.foundation.data_layer import history
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)
from alphalattice.protocols.plugin_contract.readers import BookNow, Course
from alphalattice.tools.book_risk import work

TEST_SOURCE = "src/alphalattice/control/product_host/composition/tool_calls.py"


@pytest.fixture
def day(tmp_path, monkeypatch):
    """One update of a registered workspace, and how often its book was read."""
    state = SimpleNamespace(task=uuid4(), read=[], lacks=False, young=False)

    def book_day(_operations, task):
        state.read.append(str(task))
        if state.lacks:
            raise ValueError("risk_research.positions_not_published")
        return 0.25

    def answer(*, book_day, task_id, **_readers):
        if state.young:
            return {"status": "BOOK_RISK", "not_held": [{"part": "beside_index"}]}
        try:
            return {"status": "BOOK_RISK", "volatility": book_day(task_id)}
        except tool_calls.NotHeld:
            return {"status": "BOOK_RISK"}

    monkeypatch.setattr(tool_calls, "READERS", {**tool_calls.READERS, "book_day": book_day})
    monkeypatch.setattr(work, "answer", answer)
    host = SimpleNamespace(workspace_session=SimpleNamespace(workspace=tmp_path))
    state.host = host

    def ask(**given):
        request = PortfolioResearchOperationRequest(
            operation="BOOK_RISK", task_id=state.task, **given
        )
        return tool_calls.route(WorkspaceOperationCall(host, request, "HUMAN"))

    state.ask, state.open = ask, lambda: history.open_history("w", "w", tmp_path)
    state.open()
    yield state
    history.close_history()


@pytest.mark.proves("product_host.a_days_service_answer_is_kept_with_it")
def test_an_answer_worked_out_as_an_update_ends_is_read_after_a_restart(day):
    """The book is read once, as the update ends; a Host started again reads what was kept."""
    tool_calls.keep_day(day.host, day.task)
    history.close_history()
    day.open()

    assert day.ask() == {"status": "BOOK_RISK", "volatility": 0.25}
    assert day.read == [str(day.task)]


@pytest.mark.proves("product_host.a_days_service_answer_is_kept_with_it")
def test_an_answer_that_lacks_a_part_is_worked_out_again(day):
    """What was not held then may be held now, so only a whole answer is kept."""
    day.lacks = True
    assert day.ask() == {"status": "BOOK_RISK"}
    day.lacks, day.young = False, True
    assert "volatility" not in day.ask()
    day.young = False
    assert day.ask() == day.ask() == {"status": "BOOK_RISK", "volatility": 0.25}
    assert len(day.read) == 2


@pytest.mark.proves("product_host.a_days_service_answer_is_kept_with_it")
def test_an_answer_made_by_other_code_is_worked_out_again(day, monkeypatch):
    """An upgrade that changes how a figure is made leaves no old figure on the page."""
    day.ask()
    monkeypatch.setattr(tool_calls, "made_by", lambda *_: "the next release")
    day.ask()
    day.ask()
    assert len(day.read) == 2


@pytest.mark.proves("product_host.a_days_service_answer_is_kept_with_it")
def test_a_day_beside_another_says_what_it_says_alone(day):
    """Each of two days is read where it is kept; one that names no Task is its reader's to
    refuse, and is kept nowhere."""
    own, other = day.ask(), str(uuid4())
    assert day.ask(beside=other) == day.ask(beside=other) == own | {"beside": own}
    assert day.read == [str(day.task), other]
    day.ask(beside="another")
    day.ask(beside="another")
    assert (day.read[2:], "beside" in day.ask()) == (["another"] * 2, False)


def _course(name, kind, days):
    worth = np.linspace(1.0, 1.1, len(days))
    return Course(name, kind, name, "CLOSE", days, worth[:, None], worth, price=100 * worth)


@pytest.mark.proves("product_host.a_tools_answer_has_one_form")
def test_a_tools_answer_gives_each_number_its_unit_and_its_days(day, monkeypatch):
    """A figure says what it is, from when and through when; a name nothing has, the nearest."""
    days = np.arange(np.datetime64("2025-12-29"), np.datetime64("2026-01-09"))

    def courses(_operations, names):
        if names[0] == "NVDIA":
            raise tool_calls.NotHeld("analysis.name_unknown", asked="NVDIA", nearest=["NVDA"])
        return tuple(_course(name, "SHARE", days) for name in names)

    readers = {
        "courses": courses,
        "book_now": lambda _operations: BookNow(date(2026, 1, 9), "task", {"KO": 1.0}),
        "last_filings": lambda _operations, _symbol: (),
    }
    monkeypatch.setattr(tool_calls, "READERS", {**tool_calls.READERS, **readers})

    def look(*names):
        request = PortfolioResearchOperationRequest(operation="ANALYZE_LOOK", names=names)
        return tool_calls.route(WorkspaceOperationCall(day.host, request, "HUMAN"))

    told = look("NVDA")
    assert (told["status"], told["basis"]) == ("ANALYZE_LOOK", "CLOSE_TO_CLOSE")
    figures = told["subjects"][0]["figures"]
    assert figures["return_this_year"] == {
        "value": 0.078431,
        "unit": "fraction",
        "from": "2025-12-31",
        "through": "2026-01-08",
        "count": 8,
    }
    assert (figures["return"]["from"], figures["return"]["count"]) == ("2025-12-29", 10)
    assert figures["falls_of_5pct"]["value"] == 0
    assert "volatility_annualized" in {one["figure"] for one in told["lacks"]}
    assert json.loads(json.dumps(told, allow_nan=False)) == told

    refused = look("NVDIA")
    assert (refused["status"], refused["failure_code"]) == ("REFUSED", "analysis.name_unknown")
    assert (refused["asked"], refused["nearest"]) == ("NVDIA", ["NVDA"])

    monkeypatch.setattr(tool_calls, "TAKES", {"ANALYZE_LOOK": ("INDEX",)})
    other = look("NVDA")
    assert other["failure_code"] == "analysis.kind_not_taken"
    assert (other["asked"], other["takes"]) == ("NVDA", ["INDEX"])


@pytest.mark.proves("product_host.a_forecast_is_kept_once_and_by_its_tool_alone")
def test_a_forecast_asked_for_twice_is_kept_once_and_marked_when_its_day_has_come(day, monkeypatch):
    """The tool that declares it keeps what it foretold; later the same ask says what came."""
    sessions = exchange_calendar("XNYS").sessions_in_range(date(2024, 10, 1), date(2026, 12, 21))
    days = np.array([one.date() for one in sessions], dtype="datetime64[D]")
    worth = np.exp(np.cumsum(np.random.default_rng(3).normal(0.0, 0.02, len(days))))
    shown = SimpleNamespace(through=len(days) - 5, name="KO", listing="listing-1")

    def courses(_operations, names):
        now = slice(None, shown.through)
        return tuple(
            Course(
                name if name != "KO" else shown.name,
                "SHARE",
                name,
                "CLOSE",
                days[now],
                worth[now, None],
                worth[now],
                listing=name if name != "KO" else shown.listing,
            )
            for name in names
        )

    monkeypatch.setattr(tool_calls, "READERS", {**tool_calls.READERS, "courses": courses})

    def foretell(*names, **given):
        request = PortfolioResearchOperationRequest(
            operation="ANALYZE_FORETELL", names=names or ("KO",), **given
        )
        return tool_calls.route(WorkspaceOperationCall(day.host, request, "HUMAN"))

    def kept():
        return kept_forecasts.said_ranges(day.host, "listing-1")

    with monkeypatch.context() as undeclared:
        undeclared.setattr(tool_calls, "FORETELLS", ())
        with pytest.raises(AssertionError, match="does not declare it"):
            foretell()
    assert kept() == ()
    # an hour into the next session some of it may be known: a week too is not kept
    monkeypatch.setattr(
        kept_forecasts, "utc_now", lambda: datetime(2026, 12, 15, 15, 30, tzinfo=UTC)
    )
    late = foretell(ahead="week")["deceives"][0]
    assert ("opened since the close of 2026-12-14" in late, kept()) == (True, ())
    monkeypatch.setattr(kept_forecasts, "utc_now", lambda: datetime(2026, 12, 15, 9, tzinfo=UTC))
    ranges = kept_forecasts.history_forward_record.ranges
    reads = []

    def counted(log, workspace, of):
        reads.append(of)
        return ranges(log, workspace, of)

    with monkeypatch.context() as observed:
        observed.setattr(kept_forecasts.history_forward_record, "ranges", counted)
        first = foretell()
        assert reads == ["listing-1"]
    assert first == foretell()
    assert first["subjects"][0]["kept"] is True
    # the bell rings between two names: each is told by what was written down. The first is asked
    # for before its write unit and inside it, the second finds the market open and writes nothing
    before, after = datetime(2026, 12, 15, 14, 29), datetime(2026, 12, 15, 14, 31)
    minutes = iter((before, before, after))
    monkeypatch.setattr(kept_forecasts, "utc_now", lambda: next(minutes).replace(tzinfo=UTC))
    across = foretell("PEP", "MDLZ")
    assert [one["kept"] for one in across["subjects"]] == [True, False]
    assert [len(kept_forecasts.said_ranges(day.host, name)) for name in ("PEP", "MDLZ")] == [1, 0]
    assert across["deceives"][0].startswith("MDLZ: the market has opened")
    assert across["next_requests"]["the_newest_prices"] == {"operation": "DATA_UPDATE_PLAN"}

    # A request that reaches the keeper before the bell can acquire its write unit after it.
    with monkeypatch.context() as at_open:
        clock = datetime(2026, 12, 15, 14, 29, tzinfo=UTC)
        opened = history.opened_log()
        assert opened is not None
        log, _workspace = opened
        unit = type(log).unit

        @contextmanager
        def unit_after_open(self):
            nonlocal clock
            with unit(self) as connection:
                clock = datetime(2026, 12, 15, 14, 30, tzinfo=UTC)
                yield connection

        at_open.setattr(kept_forecasts, "utc_now", lambda: clock)
        at_open.setattr(type(log), "unit", unit_after_open)
        crossing = foretell("WMT")
        assert crossing["subjects"][0]["kept"] is False
        assert kept_forecasts.said_ranges(day.host, "WMT") == ()
    monkeypatch.setattr(kept_forecasts, "utc_now", lambda: datetime(2026, 12, 15, 9, tzinfo=UTC))
    foretell(ahead="week")
    assert [one.sessions for one in kept()] == [5, 1]
    (low, high) = (first["subjects"][0]["figures"][name]["value"] for name in ("low", "high"))
    assert (kept()[1].low, kept()[1].high, kept()[1].chance) == (low, high, 0.8)

    at, shown.through, shown.name = shown.through, len(days), "NEW"  # its symbol has changed
    later = foretell()["subjects"][0]
    came = worth[at] / worth[at - 1] - 1
    week, own = later["said_before"]
    assert (week["state"], own["state"]) == ("SETTLED", "SETTLED")
    assert own["came"] == pytest.approx(came, abs=1e-6)
    assert own["held"] == (low <= came <= high)
    assert later["figures"]["held_since"]["count"] == 1

    shown.name, shown.listing = "KO", "listing-2"  # another company trades under the old symbol
    other = foretell()["subjects"][0]
    assert (other["name"], other["said_before"], "held_since" in other["figures"]) == (
        "KO",
        [],
        False,
    )
