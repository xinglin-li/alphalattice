"""The list's reports read behind the person's own work: whole once, then what each session
brought, and what comes between."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts import waits
from alphalattice.control.product_host.composition import reported_figures_task as owner
from alphalattice.control.product_host.composition import strategy_documents
from alphalattice.control.product_host.composition.company_reports import Company
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.composition.portfolio_research_operations import (
    PortfolioResearchOperations,
)
from alphalattice.control.workspace_runtime.network_access import set_network_access
from alphalattice.evidence.alternative_evidence.sources.admission import (
    DEFAULT_SOURCE_CONSENT,
    REVOKED,
    record_evidence_source_consent,
)
from alphalattice.kernel.execution import Timers
from tests._support.judged_strategies import served as served

TEST_SOURCE = "src/alphalattice/control/product_host/composition/reported_figures_task.py"
SHARES = {"AAA": "1", "BB.A": "2", "BB.B": "2", "CCC": "3", "FUND": ""}
"""The list's shares, each with its company's number; a fund has none."""


class _Reports:
    """The owner over a Host's own Tasks, a yes to filings and an SEC that counts what it is
    asked."""

    def __init__(self, live: LocalPortfolioWebSession, patch: pytest.MonkeyPatch) -> None:
        self.live, self.session = live, live.session
        self.ahead, self.asked = timedelta(), list[tuple[str, int]]()
        self.before: Callable[[str], None] = lambda _: None
        self.waiting = False
        self.day = date(2026, 12, 21)
        entries = [
            SimpleNamespace(ticker=one.replace(".", "-"), cik=cik)
            for one, cik in SHARES.items()
            if cik
        ]
        dispatcher = SimpleNamespace(
            clock=self.now, submit=live.dispatcher.submit, admit_idle=live.dispatcher.admit_idle
        )
        self.host: Any = SimpleNamespace(
            workspace_session=live.session,
            dispatcher=dispatcher,
            review=SimpleNamespace(registry=SimpleNamespace(entries=entries, registry_hash="r1")),
        )
        stamp = live.session.task_control_registry.turn_stamp
        patch.setattr(
            type(live.session.task_control_registry),
            "turn_stamp",
            lambda _: (*stamp()[:-1], "another" if self.waiting else ""),
        )
        patch.setattr(owner, "keep_up", self.keep_up)
        patch.setattr(owner, "named_source", lambda: "the store")
        patch.setattr(owner, "workspace_files_transport", lambda *_, **__: nullcontext())
        patch.setattr(owner, "closing", lambda transport: transport)
        patch.setattr(owner, "latest_settled_us_session", lambda _: self.day)
        shares = [Company(one, f"listing {one}", date(2020, 1, 2)) for one in SHARES]
        patch.setattr(owner.ReportedFiguresCommand, "companies", lambda _: shares)
        self.timers = Timers(recheck_seconds=0.05)
        self.owner = owner.ReportedFigures(self.host, self.timers)

    def keep_up(self, _port: Any, _sec: Any, _points: Any, shares: Any, cik: str) -> None:
        self.before(cik)
        self.asked.append((cik, len(shares)))

    def now(self) -> datetime:
        return datetime.now(UTC) + self.ahead

    def stands(self) -> tuple[str, str | None]:
        task = self.owner.command.task()
        return ("", None) if task is None else (task.lifecycle.value, task.failure_code)

    def until(self, lifecycle: str, code: str | None = None) -> None:
        waits.wait_until(
            lambda _: self.stands() == (lifecycle, code), timeout=60, what=f"{lifecycle} {code}"
        )

    def says(self, actor: str) -> None:
        consent = replace(DEFAULT_SOURCE_CONSENT, actor=actor)
        record_evidence_source_consent(self.session.workspace, consent)

    def close(self) -> None:
        self.owner.close(5.0)
        self.timers.close()


@pytest.fixture
def reports(
    served: Callable[[str], LocalPortfolioWebSession], monkeypatch: pytest.MonkeyPatch
) -> Iterator[_Reports]:
    # The Host's own reader of these Tasks wakes at the same moments as the test's: there is one.
    monkeypatch.setattr(PortfolioResearchOperations, "go_on_behind", lambda _: None)
    live = served("reports")
    live.start()
    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "0")  # its SEC is the test's own
    set_network_access(live.session.workspace, enabled=True, now=datetime.now(UTC))
    held = _Reports(live, monkeypatch)
    try:
        yield held
    finally:
        held.close()
        live.stop()


@pytest.mark.proves("product_host.a_lists_reports_come_in_behind_the_persons_work")
def test_a_lists_reports_come_in_once_agreed_to_and_go_on_from_where_they_stood(
    reports: _Reports, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing is read before the yes. Then a company at a time, its shares together: other work
    goes first, an SEC that does not answer is left alone a while, and neither is asked twice."""
    reports.owner.idle()
    assert not reports.owner.command.permitted() and reports.stands() == ("", None)
    reports.says("HUMAN")

    def another_waits(cik: str) -> None:
        reports.waiting = cik == "1"

    reports.before = another_waits
    reports.owner.idle()
    reports.until("BLOCKED", owner.GAVE_WAY)
    assert reports.asked == [("1", 1)] and reports.owner.command.stands == (1, 3)
    reports.waiting = False

    def silent(_cik: str) -> None:
        raise RuntimeError("alternative_evidence.sec_acquisition_failed")

    reports.before = silent
    reports.owner.idle()
    reports.until("BLOCKED", owner.NO_ANSWER)

    def unreadable(cik: str) -> None:
        if cik == "3":
            raise DataError("two companies", code="alternative_evidence.issuer_names_disagree")

    reports.before = unreadable
    reports.ahead = timedelta(minutes=16)
    kept: list[dict[str, Any]] = []
    publish = strategy_documents.publish
    monkeypatch.setattr(
        strategy_documents, "publish", lambda at, read: kept.append(read) or publish(at, read)
    )
    reports.owner.idle()
    reports.until("SUCCEEDED")
    assert reports.asked == [("1", 1), ("2", 2)] and reports.owner.command.stands is None
    assert kept == [
        {
            **{"through": "2026-12-21", "companies": 3},
            **{"unreadable": ["CCC"], "not_filers": ["FUND"]},
        }
    ]


@pytest.mark.proves("product_host.a_lists_reports_come_in_behind_the_persons_work")
def test_each_session_is_read_after_once_and_the_persons_no_ends_it(reports: _Reports) -> None:
    """A Host idle again the same day asks nothing; the next session every company once more; and
    the word taken back stops it before the next company."""
    reports.says("HUMAN")
    reports.owner.idle()
    reports.until("SUCCEEDED")
    first = reports.owner.command.task()
    reports.owner.idle()
    waits.wait_until(
        lambda _: (reports.owner._wake.seconds_until_due(reports.now()) or 0) > 3600,
        timeout=30,
        what="the next look",
    )
    assert reports.asked == [("1", 1), ("2", 2), ("3", 1)]
    reports.day += timedelta(days=1)

    def taken_back(cik: str) -> None:
        if cik == "1":
            reports.says(REVOKED)

    reports.before = taken_back
    reports.owner._wake.set_next_due(reports.now())
    reports.until("BLOCKED", owner.NOT_PERMITTED)
    second = reports.owner.command.task()
    assert first is not None and second is not None and first.task_id != second.task_id
    assert reports.asked[3:] == [("1", 1)]


@pytest.mark.proves("product_host.a_lists_reports_come_in_behind_the_persons_work")
def test_an_error_nobody_foresaw_costs_one_day(reports: _Reports) -> None:
    """The reading it ended is left to its recovery that day, and the next session's takes its
    place, the company already read last: one bad day is one day, and one Task is owed at a
    time."""
    reports.says("HUMAN")

    def breaks(cik: str) -> None:
        if cik == "2":
            raise KeyError("a fault of ours")

    reports.before = breaks
    reports.owner.idle()
    waits.wait_until(
        lambda _: reports.stands()[0] == "RECOVERY_REQUIRED", timeout=60, what="the fault"
    )
    failed = reports.owner.command.task()
    reports.before = lambda _: None
    reports.owner.idle()
    reports.day += timedelta(days=1)
    reports.owner.idle()
    reports.owner._wake.set_next_due(reports.now())
    reports.until("SUCCEEDED")

    assert failed is not None
    registry = reports.session.task_control_registry
    assert registry.task(failed.task_id).lifecycle == "CANCELLED"
    assert reports.asked == [("1", 1), ("2", 2), ("3", 1), ("1", 1)]


@pytest.mark.proves("product_host.a_lists_reports_come_in_behind_the_persons_work")
def test_a_share_that_joins_a_company_read_that_day_is_bound_with_nothing_asked(
    reports: _Reports, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The person's new list adds another share of a company while its reading makes way: taken up
    again, the reading binds that share to what it holds and asks for the company no more."""
    reports.says("HUMAN")
    first = ("AAA", "BB.A", "CCC")
    listed = [Company(one, f"listing {one}", date(2020, 1, 2)) for one in first]
    monkeypatch.setattr(owner.ReportedFiguresCommand, "companies", lambda _: list(listed))
    bound: list[tuple[str, list[str]]] = []

    def bind(_port: Any, shares: Any, cik: str, **_: object) -> bool:
        bound.append((cik, list(shares)))
        return True

    monkeypatch.setattr(owner, "bind_shares", bind, raising=False)

    def another_waits(cik: str) -> None:
        reports.waiting = cik == "2"

    reports.before = another_waits
    reports.owner.idle()
    reports.until("BLOCKED", owner.GAVE_WAY)
    listed.append(Company("BB.B", "listing BB.B", date(2020, 1, 2)))
    reports.waiting = False
    reports.owner.idle()
    reports.until("SUCCEEDED")

    assert reports.asked == [("1", 1), ("2", 1), ("3", 1)]
    assert bound == [("2", ["listing BB.B"])]


@pytest.mark.proves("product_host.a_lists_reports_come_in_behind_the_persons_work")
def test_a_company_that_could_not_be_read_is_told_after_the_reading_made_way(
    reports: _Reports,
) -> None:
    """The report of a reading taken up again names what an earlier part of it could not read."""
    reports.says("HUMAN")

    def unreadable_then_another_waits(cik: str) -> None:
        reports.waiting = cik == "2"
        if cik == "1":
            raise DataError("two companies", code="alternative_evidence.issuer_names_disagree")

    reports.before = unreadable_then_another_waits
    reports.owner.idle()
    reports.until("BLOCKED", owner.GAVE_WAY)
    reports.waiting = False
    reports.owner.idle()
    reports.until("SUCCEEDED")

    task = reports.owner.command.task()
    assert task is not None
    ((kept,),) = (
        one.evidence for one in reports.session.task_control_registry.work_items(task.task_id)
    )
    read = strategy_documents.read(reports.session.workspace, kept.content_hash)
    assert read["unreadable"] == ["AAA"]
