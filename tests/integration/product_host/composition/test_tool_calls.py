"""A tool's answer that stands with a dated update is worked out once and kept with the day. One
asked about a company no list holds has its prices brought first, by one fetch of its own, and says
what it stands on and what it lacks."""

from __future__ import annotations

import ast
import json
import sys
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from alphalattice.capabilities.data.calendar import exchange_calendar
from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.own_file import own_file
from alphalattice.control.product_host.composition import (
    company_days,
    company_prices,
    data_question,
    data_take,
    day_facts,
    entry,
    kept_forecasts,
    named_courses,
    tool_calls,
)
from alphalattice.control.product_host.composition.company_reports import NO_ANSWER, NOT_OPEN
from alphalattice.control.product_host.composition.data_question import Brought
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.composition.operation_route_families import (
    WorkspaceOperationCall,
)
from alphalattice.control.product_host.composition.research_history import ResearchHistory
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceDecisionUpdate,
)
from alphalattice.control.workspace_runtime.network_access import set_network_access
from alphalattice.control.workspace_runtime.storage.readiness import WorkspaceReadinessRepository
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.calls import tracking_price_reads
from alphalattice.foundation.market_data_ops.runtime import asked_names
from alphalattice.foundation.market_data_ops.runtime.asked_names import AskedNames
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.interface.local_application.answers import ANSWERS
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    RequestProvenance,
    refusal_words,
    worded_refusal,
)
from alphalattice.interface.local_application.client import COMPACT_ANSWER_BYTES
from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)
from alphalattice.kernel.identity import blake3_from_hex
from alphalattice.protocols.plugin_contract.readers import (
    BookNow,
    Course,
    NotHeld,
    TableBars,
    TableColumn,
    TableRows,
)
from alphalattice.protocols.plugin_contract.tool import Lack, Subject, Told
from alphalattice.tools.book_risk import work
from alphalattice.tools.compare import work as compare_work
from devtools.architecture.answer_continuations import request_line
from tests.integration.market_data_ops.runtime import test_asked_names as kept_prices
from tests.integration.market_data_ops.runtime.test_asked_names import (
    FIRST,
    FRIDAY,
    NOW,
    PROFILE,
    Source,
    _hydrated,
    _list_of,
    _member,
)
from tests.integration.product_host.composition.test_data_question import Shipped, _host

TEST_SOURCE = "src/alphalattice/control/product_host/composition/tool_calls.py"
LISTED = ("KO", "PEP", "SPY")


@pytest.fixture
def day(tmp_path, monkeypatch):
    """One update of a registered workspace, and how often its book was read."""
    final = blake3_from_hex("d" * 64)
    content = blake3_from_hex("e" * 64)
    state = SimpleNamespace(
        task=uuid4(),
        read=[],
        publications={final: 0.25},
        selected=[],
        lacks=False,
        young=False,
        final=final,
        content=content,
    )

    def book_day(_operations, task, publication):
        state.read.append(str(task))
        state.selected.append(publication)
        if state.lacks:
            raise ValueError("risk_research.positions_not_published")
        if publication is None:
            return 0.25
        if publication not in state.publications:
            raise ValueError("portfolio_update.publication_not_bound_to_task")
        return state.publications[publication]

    def answer(*, book_day, task_id, update_publication_hash=None, **_readers):
        if state.young:
            return {"status": "BOOK_RISK", "not_held": [{"part": "beside_index"}]}
        try:
            return {"status": "BOOK_RISK", "volatility": book_day(task_id, update_publication_hash)}
        except tool_calls.NotHeld:
            if not state.lacks:
                raise
            return {"status": "BOOK_RISK"}

    monkeypatch.setattr(tool_calls, "READERS", {**tool_calls.READERS, "book_day": book_day})
    monkeypatch.setattr(work, "answer", answer)
    host = SimpleNamespace(
        workspace_session=SimpleNamespace(workspace=tmp_path),
        research_updates=SimpleNamespace(final_names=lambda _: (state.content, state.final)),
    )
    state.host = host

    def ask(*, caller="HUMAN", **given):
        request = PortfolioResearchOperationRequest(
            operation="BOOK_RISK", task_id=state.task, **given
        )
        return tool_calls.route(WorkspaceOperationCall(host, request, caller))

    state.ask, state.open = ask, lambda: history.open_history("w", "w", tmp_path)
    state.open()
    yield state
    history.close_history()


@pytest.mark.proves("product_host.a_days_service_answer_is_kept_with_it")
def test_an_answer_worked_out_as_an_update_ends_is_read_after_a_restart(day, monkeypatch):
    """The book is read once, as the update ends; a Host started again reads what was kept."""
    base_answer = work.answer
    formation = date(2026, 7, 31)
    monkeypatch.setattr(
        work,
        "answer",
        lambda **readers: base_answer(**readers) | {"risk_as_of": formation.isoformat()},
    )
    monkeypatch.setattr(
        tool_calls,
        "holdout_query_notice",
        lambda days, _host, caller: (
            "This query could reach held dates."
            if days == (date.min, formation) and caller == "EXTERNAL_AUTOMATION"
            else None
        ),
    )
    with tracking_price_reads() as fresh:
        tool_calls.keep_day(day.host, day.task)
    assert fresh.days == (date.min, formation)
    history.close_history()
    day.open()

    with tracking_price_reads() as cached:
        assert day.ask(caller="EXTERNAL_AUTOMATION") == {
            "status": "BOOK_RISK",
            "volatility": 0.25,
            "risk_as_of": formation.isoformat(),
            "warnings": [
                {
                    "code": "research_holdout.query_notice",
                    "detail": "This query could reach held dates.",
                }
            ],
        }
    assert cached.days == fresh.days
    assert day.ask(update_publication_hash=day.final)["volatility"] == 0.25
    assert day.ask(update_publication_hash=day.content)["volatility"] == 0.25
    assert day.selected == [day.final]
    assert day.read == [str(day.task)]


@pytest.mark.proves("product_host.a_days_service_answer_is_kept_with_it")
def test_each_publication_of_one_update_keeps_its_own_risk(day):
    """The default is the final publication; it cannot stand for an earlier or foreign one."""
    before, foreign = (blake3_from_hex(v * 64) for v in "ac")
    final = day.final
    day.publications.update({before: 0.19, final: 0.32})
    assert day.ask()["volatility"] == 0.32
    assert day.ask(update_publication_hash=before)["volatility"] == 0.19
    assert day.ask(update_publication_hash=final)["volatility"] == 0.32

    history.close_history()
    day.open()
    assert day.ask(update_publication_hash=final)["volatility"] == 0.32
    assert day.ask(update_publication_hash=before)["volatility"] == 0.19
    assert day.ask()["volatility"] == 0.32
    refused = day.ask(update_publication_hash=foreign)
    assert (refused["status"], refused["failure_code"]) == (
        "REFUSED",
        "portfolio_update.publication_not_bound_to_task",
    )
    assert day.selected == [final, before, foreign]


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


def _all_held(names, **_asked):
    """Every company asked is a list's, and has its prices."""
    return {name: Brought(name, True, first=date(2024, 10, 1)) for name in names}


def _course(name, kind, days):
    worth = np.linspace(1.0, 1.1, len(days))
    return Course(name, kind, name, "CLOSE", days, worth[:, None], worth, price=100 * worth)


@pytest.mark.proves("product_host.a_tools_answer_has_one_form")
def test_a_tools_answer_gives_each_number_its_unit_and_its_days(day, monkeypatch):
    """A figure says what it is, from when and through when; a name nothing has, the nearest."""
    days = np.arange(np.datetime64("2025-12-29"), np.datetime64("2026-01-09"))

    def courses(_operations, names, *, read_book):
        assert callable(read_book)
        if names[0] == "NVDIA":
            raise tool_calls.NotHeld("analysis.name_unknown", asked="NVDIA", nearest=["NVDA"])
        return tuple(_course(name, "SHARE", days) for name in names)

    readers = {
        "courses": courses,
        "book_now": lambda _operations, *, read_book: BookNow(
            date(2026, 1, 9), "task", {"KO": 1.0}
        ),
        "last_filings": lambda _operations, _symbol: (),
    }
    monkeypatch.setattr(tool_calls, "READERS", {**tool_calls.READERS, **readers})
    monkeypatch.setattr(tool_calls, "bring", _all_held)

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
    monkeypatch.setattr(tool_calls, "bring", _all_held)

    def foretell(*names, **given):
        request = PortfolioResearchOperationRequest(
            operation="ANALYZE_FORETELL", names=names or ("KO",), **given
        )
        return tool_calls.route(WorkspaceOperationCall(day.host, request, "HUMAN"))

    def kept():
        return kept_forecasts.said_ranges(day.host, "listing-1")

    with monkeypatch.context() as undeclared:
        undeclared.setattr(tool_calls, "EFFECTS", {})
        with pytest.raises(AssertionError, match="handed keep undeclared"):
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


@pytest.fixture(autouse=True)
def _time_enough(monkeypatch: pytest.MonkeyPatch) -> None:
    """A slow machine's own work is not what these cases are about."""
    monkeypatch.setattr(asked_names, "ANSWER_WITHIN", 600.0)


@pytest.fixture
def host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """A workspace whose list holds KO and PEP to Friday, a session behind, and whose Host keeps
    every operation it carries out."""
    # A process keeps what it asked for by the workspace's path, and a passed case frees its own.
    folder = tmp_path / f"workspace-{uuid4().hex[:8]}"
    monkeypatch.setattr(Source, "moves", True)
    history.open_history("w1", "workspace", folder, root=tmp_path / "data")
    try:
        store, manifest = MarketDataRepository(folder), _list_of(LISTED)
        _hydrated(store, manifest, FRIDAY)
        _member(store, manifest)
        approved = {
            "as_of_timestamp": NOW.isoformat(),
            "sources": [],
            "candidates": [
                {"symbol": one, "source_memberships": []} for one in (*LISTED[:2], "LATE")
            ],
        }
        monkeypatch.setattr(
            WorkspaceReadinessRepository,
            "load",
            lambda *_asked: SimpleNamespace(active_candidate_manifest_document=approved),
        )
        monkeypatch.setattr(
            MarketDataRepository, "source_admission_manifest", lambda *_a, **_k: manifest
        )
        spy = AskedNames(folder, PROFILE).listing_id("SPY")
        # the list here holds the index as any other of its names
        monkeypatch.setattr(data_question, "asked_names", lambda at: AskedNames(at, PROFILE))
        monkeypatch.setattr(named_courses, "index_listing", lambda _workspace: spy)
        for reader in (named_courses, tool_calls):  # as a list's preparation leaves it
            monkeypatch.setattr(reader, "prepared_index", lambda _workspace: (store, spy))
        monkeypatch.setattr(named_courses, "listed_companies", lambda *_asked: {})
        yield _served(folder)
    finally:
        history.release_history()


def _served(folder: Path) -> Any:
    """A Host over the folder that keeps every operation it carries out."""
    made = _host(folder, Source())
    made.done, made.activations, made.workspace_manifest = [], None, None
    made.goals.first_use = lambda: None
    made.goals.preparation_completed = lambda: False
    made.workspace_session.task_control_registry = SimpleNamespace(
        tasks=tuple, has_tasks=lambda task_kind: False
    )

    def execute(request: Any, *, caller: Any) -> dict[str, Any]:
        made.done.append((request.operation, request.companies))
        return data_question.route(WorkspaceOperationCall(made, request, caller))

    made.execute = execute
    return made


@pytest.fixture
def bare(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """The same over a folder where no list was ever prepared."""
    monkeypatch.setattr(Source, "moves", True)
    folder = tmp_path / "project" / "workspaces" / f"research-{uuid4().hex[:8]}"
    history.open_history("w1", "workspace", folder, root=tmp_path / "data")
    try:
        yield _served(folder)
    finally:
        history.release_history()


def _ask(
    host: Any,
    tool: str,
    *names: str,
    caller: Any = "EXTERNAL_AUTOMATION",
    sent: RequestProvenance | None = None,
) -> dict[str, Any]:
    """One question, with what its request says of the session that sends it."""
    scope = REQUEST_PROVENANCE.set(sent)
    try:
        if tool == "take":
            asked = {"table_names": ", ".join(names), "table_fields": "close"}
            request = PortfolioResearchOperationRequest(operation="DATA_TAKE", **asked)
            return data_take.route(WorkspaceOperationCall(host, request, caller))
        name = f"ANALYZE_{tool.upper()}"
        request = PortfolioResearchOperationRequest(operation=name, names=names)
        return tool_calls.route(WorkspaceOperationCall(host, request, caller))
    finally:
        REQUEST_PROVENANCE.reset(scope)


def _nothing_early(_names: Sequence[str], _days: tuple[date, date]) -> list[str]:
    return []


def _why(answer: dict[str, Any], name: str) -> list[str]:
    return [one["why"] for one in answer.get("lacks", ()) if one["name"] == name and "why" in one]


@pytest.mark.proves("product_host.a_tool_brings_the_prices_it_lacks")
@pytest.mark.parametrize("tool", ["look", "compare", "relate", "foretell", "take"])
def test_a_tool_brings_a_company_no_list_holds_once(host: Any, tool: str) -> None:
    """By its symbol or its name, by one fetch that is an operation of its own; asked again, or
    about a list's company alone, nothing is sent and nothing is written."""
    source = host.data_update.provider
    listed = _ask(host, tool, "KO", "PEP")
    assert listed.get("status") != "REFUSED" and not host.done and not source.asked
    assert not (host.workspace_session.workspace / "asked-names.duckdb").exists()

    first = _ask(host, tool, "Rocket Lab", "KO")
    assert first.get("status") != "REFUSED"
    assert [one for one, _ in source.asked] == ["RKLB"]
    assert host.done == [("DATA_FETCH", ("RKLB",))]
    if tool == "take":
        assert "'RKLB', 'KO'" in first["statement"] and first["last_day"] == "2026-08-03"
    else:
        by_name = {one["name"]: one for one in first["subjects"]}
        rocket, coke = by_name["RKLB"], by_name["KO"]
        assert (rocket["in_a_list"], rocket["prices_from"]) == (False, "2026-05-01")
        assert rocket["fetched_now"] and "in_a_list" not in coke and "sector" not in rocket
        (lack,) = [one for one in first["lacks"] if one.get("why") == "asked_names.in_no_list"]
        assert (lack["name"], lack["figure"]) == ("RKLB", "sector, place_among_others, filings")

    again = _ask(host, tool, "RKLB", "KO")
    assert len(source.asked) == len(host.done) == 1
    assert tool == "take" or not any(one.get("fetched_now") for one in again["subjects"])


@pytest.mark.proves("product_host.a_tool_brings_the_prices_it_lacks")
@pytest.mark.parametrize(
    ("source", "asked", "holds", "refused"),
    [
        ("SELECT * FROM price WHERE symbol = 'NVDA'", ["NVDA"], True, None),
        ("SELECT * FROM price WHERE symbol = 'NVDA'", ["NVDA"], False, "asked_names.offline"),
        ("SELECT * FROM price WHERE day > DATE '2030-01-01'", None, False, "data_take.empty"),
        ("a-kept-table", None, True, None),
    ],
    ids=["brought", "not to be had", "no company named", "a kept table"],
)
def test_a_tables_statement_brings_the_companies_it_names(source, asked, holds, refused):
    """A table of a company not read here yet is read once its prices came; where they cannot
    come, the refusal is of the company and never of the days."""
    sent: list[list[str]] = []
    rows = TableRows({}, np.empty(0, dtype="datetime64[D]"), {"from": source, "do": []}, None)

    def ask(names: Sequence[str]) -> dict[str, Brought]:
        sent.append(list(names))
        lack = None if holds else Lack("NVDA", "prices", "a price", 0, why="asked_names.offline")
        return {name: Brought(name, first=FRIDAY if holds else None, lack=lack) for name in names}

    def read(_source: str) -> TableRows:
        if not holds:
            raise NotHeld("data_take.empty")
        return rows

    if refused is None:
        assert tool_calls._rowed(read, ask, _nothing_early, source) is rows
    else:
        with pytest.raises(NotHeld) as said:
            tool_calls._rowed(read, ask, _nothing_early, source)
        assert str(said.value) == refused
        assert ("asked" in said.value.said) is (asked is not None)
    assert sent == ([] if asked is None else [asked])


@pytest.mark.proves("product_host.a_tool_brings_the_prices_it_lacks")
@pytest.mark.parametrize("empty", [False, True], ids=["rows of one", "no row by its filters"])
def test_a_table_of_two_says_which_could_not_be_brought_and_why(empty: bool) -> None:
    """The rows of the one that stands never pass for both; a filter that leaves none of them is
    told as that, not as the company that is missing."""
    lack = Lack("GONE", "prices", "a price", 0, why="asked_names.offline", detail="It is offline.")
    brought = {"KO": Brought("KO", first=FRIDAY), "GONE": Brought("GONE", lack=lack)}

    def read(source: str) -> TableRows:
        if empty:
            raise NotHeld("data_take.empty")
        return TableRows(
            {}, np.empty(0, dtype="datetime64[D]"), {"from": source}, None, notes=("b",)
        )

    def ask(_names: Sequence[str]) -> dict[str, Brought]:
        return brought

    source = "SELECT * FROM price WHERE symbol IN ('KO', 'GONE')"
    if empty:
        with pytest.raises(NotHeld, match=r"data_take\.empty"):
            tool_calls._rowed(read, ask, _nothing_early, source)
    else:
        assert tool_calls._rowed(read, ask, _nothing_early, source).notes == (
            "GONE: It is offline.",
            "b",
        )


@pytest.mark.proves("product_host.a_tool_brings_the_prices_it_lacks")
def test_a_table_that_names_too_many_to_bring_says_that_none_was_sent_for() -> None:
    def ask(_names: Sequence[str]) -> dict[str, Brought]:
        raise NotHeld("asked_names.too_many_to_fetch")

    def read(source: str) -> TableRows:
        return TableRows({}, np.empty(0, dtype="datetime64[D]"), {"from": source}, None)

    said = tool_calls._rowed(
        read, ask, _nothing_early, "SELECT * FROM price WHERE symbol = 'KO'"
    ).notes
    assert len(said) == 1 and "none was sent for" in said[0]


@pytest.mark.proves("product_host.a_figure_beside_never_takes_the_answer")
@pytest.mark.parametrize("tool", ["look", "compare", "relate", "foretell"])
def test_a_company_is_answered_for_where_the_index_beside_it_did_not_come(
    bare: Any, tool: str
) -> None:
    """Its own figures are the same without SPY, which the answer says it lacks, and stands beside
    them the next time it comes."""

    def own(answer: dict[str, Any]) -> dict[str, dict[str, Any]]:
        beside = {"SPY", "index_return"}
        return {
            one["name"]: {name: of for name, of in one["figures"].items() if name not in beside}
            for one in answer["subjects"]
            if one["name"] not in beside
        }

    bare.data_update.provider.cut["SPY"] = ["slow"]
    first = _ask(bare, tool, "RKLB", "VTI")
    assert first.get("status") != "REFUSED"
    assert _why(first, "SPY") == ["asked_names.not_in_time"]
    again = _ask(bare, tool, "RKLB", "VTI")
    assert again.get("status") != "REFUSED" and not _why(again, "SPY")
    assert own(first).keys() == own(again).keys() == {"RKLB", "VTI"}
    if tool in {"look", "compare"}:  # the other two are of what stands beside, or of a longer past
        assert own(first) == own(again) and own(first)["RKLB"]
    if tool == "look":
        assert "index_return" in again["subjects"][0]["figures"]


@pytest.mark.proves("product_host.a_figure_beside_never_takes_the_answer")
def test_a_question_of_the_index_alone_says_that_it_did_not_come(bare: Any) -> None:
    """With nothing else to set the company beside, or asked by its own name, SPY is refused."""
    source = bare.data_update.provider
    for names, tool in ((("RKLB",), "relate"), (("spy",), "look")):
        source.cut["SPY"] = ["slow"]
        refused = _ask(bare, tool, *names)
        assert (refused["status"], refused["asked"]) == ("REFUSED", "SPY")
        assert refused["failure_code"] == "asked_names.not_in_time"

    for name in ("000300", "000300.SS"):
        refused = _ask(bare, "look", name)
        assert refused["failure_code"] == "analysis.index_fund_not_held", refused
        assert refused["index"] == "CSI 300"
    for name in ("S&P 500 level", "index:S&P 500"):
        refused = _ask(bare, "look", name)
        assert refused["failure_code"] == "analysis.index_level_not_held", refused
        assert refused["index"] == "S&P 500" and refused["fund"] == "SPY"

    refused = _ask(bare, "look", "index:Hang Seng")
    assert refused["failure_code"] == "analysis.index_level_not_held", refused
    assert refused["fund"] == "2800.HK"

    shared = _gap(bare, "SPY", "S&P 500")
    assert shared["failure_code"] == "analysis.gap_same_name", shared
    assert "SPY" in shared["detail"] and "S&P 500" in shared["detail"]


def _gap(host: Any, *pair: str) -> dict[str, Any]:
    """How the gap between two shares behaves, as a person asks it."""
    request = PortfolioResearchOperationRequest(operation="ANALYZE_GAP", pair=pair)
    return tool_calls.route(WorkspaceOperationCall(host, request, "EXTERNAL_AUTOMATION"))


@pytest.mark.proves("product_host.a_listed_companys_longer_past_is_asked_for")
@pytest.mark.parametrize("second", ["PEP", "RKLB"], ids=["both-listed", "one-listed"])
def test_a_gap_over_years_the_list_does_not_hold_is_answered(
    host: Any, monkeypatch: pytest.MonkeyPatch, second: str
) -> None:
    """The longer past comes by one fetch and stands beside the list's own, each series whole from
    one store: these prices are three times the list's. No other question's figures move."""
    source, workspace = host.data_update.provider, host.workspace_session.workspace
    monkeypatch.setattr(Source, "since", date(2022, 1, 3))
    monkeypatch.setattr(Source, "scale", 3.0)
    looks = {"pair_look": lambda *_asked: 1}  # how often a pair was looked at is a goal's to say
    monkeypatch.setattr(tool_calls, "READERS", {**tool_calls.READERS, **looks})
    before = _ask(host, "look", "KO")
    assert not source.asked

    answer = _gap(host, "KO", second)
    assert answer.get("status") != "REFUSED"
    assert host.done == [("DATA_FETCH", ("KO", second))]
    told = {one["name"]: one for one in answer["subjects"]}
    assert told["KO"]["in_a_list"] and told["KO"]["prices_from"] == "2022-01-03"
    assert not _why(answer, "KO")
    assert _gap(host, "KO", second).get("status") != "REFUSED" and len(host.done) == 1

    listing = AskedNames(workspace, PROFILE).listing_id("KO")
    span = date.min, date.max
    (own,) = day_facts.listing_prices(workspace, (listing,), *span, asked_for=()).values()
    (longer,) = day_facts.listing_prices(
        workspace, (listing,), *span, asked_for=(listing,)
    ).values()
    assert (own.sessions[0].item(), longer.sessions[0].item()) == (FIRST, date(2022, 1, 3))
    assert max(own.close_split_adjusted) < 200 < min(longer.close_split_adjusted)
    after = _ask(host, "look", "KO")
    assert after["subjects"][0]["figures"] == before["subjects"][0]["figures"]


@pytest.mark.proves("product_host.a_listed_companys_longer_past_is_asked_for")
def test_a_gap_that_may_not_send_for_the_longer_past_says_so(
    host: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the network off, or a source that is not reached, that is the reason told, and none
    where older prices that a named list brought stand here before the list's own."""
    source, workspace = host.data_update.provider, host.workspace_session.workspace
    source.cut = {"KO": ["lost"], "PEP": ["lost"]}
    assert _gap(host, "KO", "PEP")["failure_code"] == "asked_names.source_unreached"
    monkeypatch.setattr(Source, "fetches_locally", False)
    set_network_access(workspace, enabled=False, now=NOW)
    asked = len(source.asked)
    refused = _gap(host, "KO", "PEP")
    assert refused["failure_code"] == "asked_names.network_not_allowed"
    assert refused["asked"] in {"KO", "PEP"} and len(source.asked) == asked

    monkeypatch.setattr(Source, "since", date(2022, 1, 3))
    monkeypatch.setattr(kept_prices, "FIRST", date(2022, 1, 3))
    was = replace(_list_of(("KOWAS", "PEPWAS")), revision_sha256="sha256:" + "2" * 64)
    _hydrated(MarketDataRepository(workspace), was, date(2026, 6, 30))
    ids = {one.symbol.removesuffix("WAS"): [([one.listing_id], None)] for one in was.listings}
    monkeypatch.setattr(history, "older_pieces", lambda _cutoff: ids)
    looks = {"pair_look": lambda *_asked: 1}  # how often a pair was looked at is a goal's to say
    monkeypatch.setattr(tool_calls, "READERS", {**tool_calls.READERS, **looks})
    answer = _gap(host, "KO", "PEP")
    assert answer.get("status") != "REFUSED", answer
    told = {one["name"]: one for one in answer["subjects"]}
    assert told["KO"]["prices_from"] == "2022-01-03" and not told["KO"]["fetched_now"]
    assert len(source.asked) == asked and not _why(answer, "KO")
    listing = AskedNames(workspace, PROFILE).listing_id("KO")
    span = date.min, date.max
    (own,) = day_facts.listing_prices(workspace, (listing,), *span, asked_for=()).values()
    (whole,) = day_facts.listing_prices(workspace, (listing,), *span, asked_for=(listing,)).values()
    assert own.sessions[0].item() == FIRST and (np.diff(whole.sessions).astype(int) > 0).all()
    assert [*own.close_split_adjusted] == [*whole.close_split_adjusted][-len(own.sessions) :]

    # what was fetched once and begins later than what is held is not read in its place
    ends = whole.sessions[-1].item()
    later = {listing: (date(2025, 1, 2), ends)}
    fetched = SimpleNamespace(listing_raw_ranges=lambda *_, **__: later)
    monkeypatch.setattr(AskedNames, "store", lambda _self: fetched)
    (again,) = day_facts.listing_prices(workspace, (listing,), *span, asked_for=(listing,)).values()
    assert (again.sessions == whole.sessions).all()

    # of two older pieces the newer one's holes stay, as `price` keeps them
    days = [date(2022, 1, day) for day in range(1, 8)]
    shown = {"newer": (days[2], days[4]), "older": (days[0], days[1], days[3], days[6])}
    market = SimpleNamespace(raw_bar_sessions_by_listing=lambda *_, **__: shown)
    held = {"KO": [(["newer"], None), (["gone", "older"], days[2])]}
    monkeypatch.setattr(history, "older_pieces", lambda _cutoff: held)
    past = data_question.older_prices(workspace, market, {listing: days[5]}, date.max)[listing]
    assert past.parts == [("newer", days[5]), ("older", days[2])]
    assert past.days == [days[0], days[1], days[2], days[4]]


@pytest.mark.proves("product_host.a_question_needs_no_list")
@pytest.mark.parametrize("tool", ["look", "compare", "relate", "foretell", "take"])
def test_a_question_is_answered_where_no_list_is_prepared(bare: Any, tool: str) -> None:
    """The index the answer stands beside comes by the same fetch, once; nothing makes a store of
    lists, and what was asked about is told with the two ways on."""
    source, workspace = bare.data_update.provider, bare.workspace_session.workspace
    first = _ask(bare, tool, "RKLB", "VTI")
    assert first.get("status") != "REFUSED"
    beside = set() if tool == "take" else {"SPY"}
    assert {one for one, _ in source.asked} == {"RKLB", "VTI"} | beside
    assert _ask(bare, tool, "RKLB", "VTI").get("status") != "REFUSED"
    assert len(source.asked) == 2 + len(beside)  # none of them twice
    if beside:
        assert not _why(first, "SPY")
        told = {one["name"]: one.get("in_a_list") for one in first["subjects"]}
        assert (told["RKLB"], told["VTI"]) == (False, False)
    assert not (workspace / "market-data.duckdb").exists()

    stands = data_question.without_a_list(workspace)
    assert (stands["status"], stands["companies"]) == ("NO_LIST_CHOSEN", 2)
    assert [one["symbol"] for one in stands["asked_about"]] == ["RKLB", "VTI"]
    assert {*stands["next_commands"]} == {"ask", "first_use"}


@pytest.mark.proves("product_host.a_question_needs_no_list")
@pytest.mark.parametrize("road", ["tool", "statement"])
def test_twenty_companies_are_answered_and_the_index_beside_them_is_said(
    bare: Any, monkeypatch: pytest.MonkeyPatch, road: str
) -> None:
    """The index is none of the twenty a question may name, and the sentence of what was read
    names it; a twenty-first company is one too many, and nothing is sent for."""
    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    source = bare.data_update.provider = Shipped()
    names = [f"Q{one}" for one in "ABCDEFGHIJKLMNOPQRSTU"]

    def ask(asked: list[str]) -> dict[str, Any]:
        if road == "tool":
            return _ask(bare, "look", *asked)
        listed = ", ".join(f"'{one}'" for one in [*asked, "SPY"])
        request = PortfolioResearchOperationRequest(
            operation="DATA_ASK",
            experience_statement=f"SELECT DISTINCT symbol FROM price WHERE symbol IN ({listed})",
        )
        return data_question.route(WorkspaceOperationCall(bare, request, "EXTERNAL_AUTOMATION"))

    ask(names)
    assert not source.asked
    answer = ask(names[:20])
    assert answer.get("status") != "REFUSED", answer
    assert {one for one, _ in source.asked} == {*names[:20], "SPY"}
    assert all(one in answer["network_use"]["words"] for one in ("QA", "QT", "SPY"))


@pytest.mark.proves("product_host.a_question_needs_no_list")
def test_what_only_a_list_gives_is_refused_with_the_first_use(bare: Any) -> None:
    """A strategy at work, its book and an industry need one; beside a company they are left out,
    or stop the question where the tool would run them, and the source is not asked for them."""
    workspace = bare.workspace_session.workspace
    for name in ("strategy:trend", "sector:Energy"):
        refused = worded_refusal(_ask(bare, "look", name), workspace=workspace, now=NOW)
        assert refused["failure_code"] == "analysis.no_list_prepared"
        assert "first-use prepare" in refused["command"]
    empty = _ask(bare, "look", "book")
    assert empty["failure_code"] == "analysis.nothing_at_work"
    assert (
        empty["detail"]
        == "This workspace has no research positions yet. They come with a first use."
    )
    assert empty["next_action"] == "BEGIN_A_FIRST_USE"
    assert not bare.done and not bare.data_update.provider.asked
    told = _ask(bare, "look", "RKLB", "sector:Energy")
    assert [one["name"] for one in told["subjects"]] == ["RKLB"]
    assert _why(told, "sector:Energy") == ["analysis.no_list_prepared"]


@pytest.mark.proves("product_host.a_question_needs_no_list")
@pytest.mark.parametrize(
    ("tool", "why"),
    [("compare", "nothing_at_work"), ("relate", "nothing_at_work"), ("foretell", "kind_not_taken")],
)
def test_the_book_has_no_performance_without_a_running_strategy(
    bare: Any, tool: str, why: str
) -> None:
    """An inactive book does not ask for prices or register a forecast, and a tool that takes no
    book at all says that, not that one is to be put to work."""
    refused = _ask(bare, tool, "book", "KO")
    assert refused["failure_code"] == f"analysis.{why}"
    assert not bare.done and not bare.data_update.provider.asked


@pytest.mark.proves("product_host.a_tool_brings_the_prices_it_lacks")
def test_two_questions_at_once_send_for_a_company_once(host: Any) -> None:
    """The later waits for the earlier's fetch, and both are answered from what it brought."""
    source = host.data_update.provider
    source.hold = Event()
    with ThreadPoolExecutor(2) as people:
        asked = [people.submit(_ask, host, tool, "RKLB", "KO") for tool in ("look", "relate")]
        assert source.reached.wait(60)
        source.hold.set()
        told = [one.result(120) for one in asked]
    assert [one for one, _ in source.asked] == ["RKLB"]
    assert {one["subjects"][0]["prices_from"] for one in told} == {"2026-05-01"}


@pytest.mark.proves("product_host.a_question_needs_no_list")
def test_a_curve_of_the_latest_year_is_set_beside_nothing(bare: Any, tmp_path: Path) -> None:
    """Every price here is of the year that stays closed until a strategy is put to work, those
    this question itself has brought included."""
    seen = tmp_path / "seen.csv"
    days = np.arange("2026-05-04", "2026-08-01", dtype="datetime64[D]")
    worth = np.linspace(1.0, 1.4, len(days))
    lines = [f"{day},{one:.4f}" for day, one in zip(days, worth, strict=True)]
    seen.write_text("\n".join(["day,worth", *lines]) + "\n", encoding="utf-8")
    asked = _table(str(seen), [{"do": "curve", "of": "worth"}])
    request = PortfolioResearchOperationRequest(**asked)
    told = tool_calls.route(WorkspaceOperationCall(bare, request, "EXTERNAL_AUTOMATION"))
    assert told.get("failure_code") == "analysis.prices_not_held", told


@pytest.mark.proves("product_host.a_tool_brings_the_prices_it_lacks")
def test_the_figures_end_on_the_last_day_all_asked_have_and_the_index_on_its_own(host: Any) -> None:
    """The list stands a session behind the fund that was fetched: alone it is told to its own last
    day, the index beside it to the index's; beside a list's company, to that company's."""
    alone = _ask(host, "look", "VTI")["subjects"][0]["figures"]
    assert alone["return"]["through"] == "2026-08-03"
    assert alone["index_return"]["through"] == "2026-07-31"
    both = _ask(host, "look", "VTI", "KO")
    assert {one["figures"]["return"]["through"] for one in both["subjects"]} == {"2026-07-31"}
    assert any("VTI" in said and "2026-08-03" in said for said in both["deceives"])


@pytest.mark.proves("product_host.a_tool_brings_the_prices_it_lacks")
@pytest.mark.parametrize("tool", ["look", "foretell", "take"])
def test_a_name_that_has_no_price_is_left_out_and_told(host: Any, tool: str) -> None:
    """The others are answered for. A symbol nobody knows is asked of the source once, and one that
    two companies fit is never asked; where nothing asked for stands, the question is refused."""
    told = _ask(host, tool, "KO", "NOPE", "Alphabet")
    unknown = "data_take.name_unknown" if tool == "take" else "analysis.name_unknown"
    assert told.get("status") != "REFUSED"
    assert _why(told, "NOPE") == [unknown]
    assert _why(told, "Alphabet") == ["asked_names.several_fit"]
    fits = next(one for one in told["lacks"] if one["name"] == "Alphabet")
    assert fits["nearest"] == ["GOOGL", "GOOG"] and fits["next_step"]
    refused = _ask(host, tool, "NOPE")
    assert (refused["status"], refused["failure_code"]) == ("REFUSED", unknown)
    assert [one["name"] for one in refused["lacks"]] == ["NOPE"]
    assert [one for one, _ in host.data_update.provider.asked] == ["NOPE"]


@pytest.mark.proves("product_host.a_tool_brings_the_prices_it_lacks")
@pytest.mark.parametrize("tool", ["compare", "relate"])
def test_a_tool_that_needs_every_name_is_refused_for_want_of_one(host: Any, tool: str) -> None:
    refused = _ask(host, tool, "KO", "NOPE")
    assert (refused["status"], refused["asked"]) == ("REFUSED", "NOPE")
    assert _why(refused, "NOPE") == ["analysis.name_unknown"]


@pytest.mark.proves("product_host.a_tool_brings_the_prices_it_lacks")
def test_who_may_only_read_starts_no_fetch_and_is_given_the_command(
    host: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A session that only reads, the service's own run, and a workspace whose network is off, whose
    refusal carries the person's one question; more than 20 names are never sent for."""
    command = "alphalattice data fetch RKLB"
    reads = _ask(host, "look", "RKLB", sent=RequestProvenance(reads_only=True))
    service = _ask(host, "look", "RKLB", caller="SERVICE_AUTOMATION")
    assert reads == service and reads["command"] == command
    assert reads["failure_code"] == "asked_names.session_reads_only"
    host.done.clear()
    assert _ask(host, "look", "book")["failure_code"] == "analysis.nothing_at_work"
    many = _ask(host, "take", *(f"Q{chr(65 + n)}Z" for n in range(21)))
    assert many["failure_code"] == "asked_names.too_many_to_fetch"
    assert not host.done and not host.data_update.provider.asked

    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    host.data_update.provider = None
    set_network_access(host.workspace_session.workspace, enabled=False, now=NOW)
    told = _ask(host, "look", "KO", "RKLB")
    assert _why(told, "RKLB") == ["asked_names.network_not_allowed"]
    assert next(one for one in told["lacks"] if one["name"] == "RKLB")["next_step"] == command
    workspace = host.workspace_session.workspace
    stopped = worded_refusal(_ask(host, "look", "RKLB"), workspace=workspace, now=NOW)
    assert [one["code"] for one in stopped["person_questions"]] == ["network.asked_prices"]
    assert host.done == [("DATA_FETCH", ("RKLB",))] * 2  # which alone says whether it may be sent


@pytest.mark.proves("product_host.a_tool_brings_the_prices_it_lacks")
def test_a_lists_company_with_no_price_yet_is_told_with_the_command_that_brings_it(
    host: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A table is never empty without saying so, and one of others names the company it lacks."""
    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    host.data_update.provider = None
    set_network_access(host.workspace_session.workspace, enabled=False, now=NOW)
    alone = _ask(host, "take", "LATE")
    assert alone["failure_code"] == "asked_names.network_not_allowed"
    assert alone["command"] == "alphalattice data fetch LATE"
    mixed = _ask(host, "take", "KO", "LATE")
    assert mixed.get("status") != "REFUSED" and "'LATE'" not in mixed["statement"]
    assert _why(mixed, "LATE") == ["asked_names.network_not_allowed"]


@pytest.mark.proves("product_host.a_tool_brings_the_prices_it_lacks")
def test_our_own_words_are_no_company_to_any_command(host: Any) -> None:
    """`book`, a strategy and an industry are never asked of the source; the index is a list's."""
    ours = ("Book", "strategy:trend", "sector:Energy")
    took = _ask(host, "take", "KO", *ours)
    assert [_why(took, one) for one in ours] == [["asked_names.not_a_company"]] * 3
    request = PortfolioResearchOperationRequest(operation="DATA_FETCH", companies=(*ours, "SPY"))
    told = data_question.route(WorkspaceOperationCall(host, request, "HUMAN"))["companies"]
    assert [one.get("why") for one in told] == ["asked_names.not_a_company"] * 3 + [None]
    assert told[-1]["in_a_list"] and not host.data_update.provider.asked


@pytest.mark.proves("product_host.a_tool_brings_the_prices_it_lacks")
def test_an_industry_or_a_strategy_that_is_not_here_leaves_the_others_told(
    host: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As a company without a price does, and the others' prices are read once; a tool that needs
    every name is refused for it."""
    read, reads = named_courses.listing_prices, []

    def counted(*asked: Any, **how: Any) -> Any:
        reads.append(asked)
        return read(*asked, **how)

    monkeypatch.setattr(named_courses, "listing_prices", counted)
    told = _ask(host, "look", "KO", "sector:Nowhere", "book")
    assert len(reads) == 1
    assert [one["name"] for one in told["subjects"]] == ["KO"]
    assert _why(told, "sector:Nowhere") == ["analysis.name_unknown"]
    assert _why(told, "book") == ["analysis.nothing_at_work"]
    refused = _ask(host, "look", "sector:Nowhere", "book")
    assert refused["status"] == "REFUSED" and len(refused["lacks"]) == 2
    assert _ask(host, "compare", "KO", "sector:Nowhere")["asked"] == "sector:Nowhere"


@pytest.mark.proves("product_host.a_tool_brings_the_prices_it_lacks")
def test_what_somebody_asked_about_changes_no_figure_of_a_book(host: Any) -> None:
    """A company its lists have no price of has none on a book's page after a fetch of it either."""
    workspace = host.workspace_session.workspace
    listings = [AskedNames(workspace, PROFILE).listing_id(one) for one in ("KO", "RKLB")]
    days = [date(2026, 7, 29), date(2026, 7, 30), FRIDAY]

    def page() -> Any:
        held = np.array([True, True])
        return company_prices.list_prices(workspace, listings, days, FRIDAY, [None, None], held)

    before = page().close
    assert np.isfinite(before[:, 0]).all() and np.isnan(before[:, 1]).all()
    assert _ask(host, "look", "RKLB")["status"] == "ANALYZE_LOOK"
    np.testing.assert_array_equal(page().close, before)


@pytest.mark.proves("product_host.a_tool_brings_the_prices_it_lacks")
def test_a_statement_names_the_symbols_that_stand_nowhere_and_fetches_none(
    host: Any, tmp_path: Path
) -> None:
    """By `=` and by `IN`, wherever they stand in it, with the command that brings them."""
    for asked in (
        "SELECT count(*) FROM price WHERE symbol = 'RKLB'",
        "WITH two AS (SELECT * FROM price p WHERE p.symbol IN ('KO', 'RKLB')) SELECT * FROM two",
        "SELECT day FROM price WHERE 'RKLB' = symbol OR symbol = 'KO'",
    ):
        found = history.read_sql(statement=asked)
        assert found is not None
        (note,) = (
            note for note in found["notes"] if note.startswith("No company here has the symbol ")
        )
        assert "symbol RKLB," in note and "`alphalattice data fetch RKLB`" in note
    staged = tmp_path / "data" / "staging" / "from.parquet"
    alone = "SELECT day FROM price WHERE symbol = 'RKLB'"
    with pytest.raises(DataError, match="`alphalattice data fetch RKLB`"):  # a table begins so
        history.read_table(statement=alone, to=staged, at_most=1000)
    held = history.read_sql(statement="SELECT day FROM price WHERE symbol = 'KO' AND close > 1")
    assert held is not None and held["notes"] == []
    request = PortfolioResearchOperationRequest(
        operation="DATA_TAKE", experience_statement="SELECT * FROM price WHERE symbol = 'RKLB'"
    )
    refused = data_take.route(WorkspaceOperationCall(host, request, "EXTERNAL_AUTOMATION"))
    assert refused["failure_code"] == "data_take.empty"
    assert "alphalattice data fetch RKLB" in refused["detail"]
    assert not host.done


@pytest.mark.proves("product_host.a_tool_brings_the_prices_it_lacks")
@pytest.mark.parametrize("road", ["tool", "statement", "table"])
def test_what_was_read_is_said_also_where_the_answer_is_refused_after_it(
    host: Any, monkeypatch: pytest.MonkeyPatch, road: str
) -> None:
    """The prices came and the question still has no answer: whose they are and under whose yes is
    told all the same."""
    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    host.data_update.provider = Shipped()
    if road == "tool":
        answer = _ask(host, "relate", "VTI", "NOPE")  # it takes every name or none
    elif road == "table":
        monkeypatch.setattr(data_take.history, "take_table", _unreadable)
        answer = _ask(host, "take", "VTI")
    else:
        statement = "SELECT no_such_column FROM price WHERE symbol = 'VTI'"
        request = PortfolioResearchOperationRequest(
            operation="DATA_ASK", experience_statement=statement
        )
        asked = WorkspaceOperationCall(host, request, "EXTERNAL_AUTOMATION")
        answer = data_question.route(asked)
    assert answer["status"] == "REFUSED"
    assert "VTI" in answer["network_use"]["words"]
    assert answer["network_use"]["under"] == "ASKED"


def _unreadable(**_asked: Any) -> Any:
    raise DataError("the statement does not read", code="experience.sql_invalid")


@pytest.mark.proves("product_host.a_tool_brings_the_prices_it_lacks")
def test_a_tool_and_a_statement_read_the_prices_of_the_companies_they_name(
    host: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each says once what it read. A question of prices reads no report, a statement on reports
    does, and one that names no company, or whose company stands here, sends for nothing."""
    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    named: list[list[str]] = []

    def reports(_workspace: Path, shares: Any, *_asked: Any, **limits: Any) -> dict[str, Any]:
        named.append([one.symbol for one in shares])
        why = NO_ANSWER if limits["permitted"]() else NOT_OPEN
        return {one.symbol: {"read_now": False, "why": why} for one in shares}

    monkeypatch.setattr(data_question, "bring_reports", reports)
    host.data_update.provider = Shipped()

    def ask(statement: str, caller: Any = "EXTERNAL_AUTOMATION") -> dict[str, Any]:
        asked = PortfolioResearchOperationRequest(
            operation="DATA_ASK", experience_statement=statement
        )
        answer = data_question.route(WorkspaceOperationCall(host, asked, caller))
        ANSWERS["DATA_ASK"].model_validate(answer)
        return answer

    looked = _ask(host, "look", "RKLB")
    assert looked["network_use"]["under"] == "ASKED"
    assert looked["network_use"]["words"].count("read from Yahoo just now") == 1
    assert not named and "network_use" not in _ask(host, "look", "RKLB")
    host.done.clear()
    assert not ask("SELECT count(*) FROM price WHERE symbol = 'VTI'", "SERVICE_AUTOMATION")["rows"][
        0
    ][0]
    priced = ask("SELECT count(*) FROM price WHERE symbol = 'VTI'")
    assert priced["rows"][0][0] > 0 and "VTI" in priced["network_use"]["words"]
    assert not named and host.done == [("DATA_FETCH", ("VTI",))]
    for none in ("symbol = 'KO'", "close > 1", "symbol = 'VTI'"):
        assert "network_use" not in ask(f"SELECT count(*) FROM price WHERE {none}")
    assert len(host.done) == 1
    filed = ask("SELECT form FROM filing WHERE symbol = 'VTI'")
    assert named == [["VTI"]]
    assert filed["notes"][-1] == f"VTI: {refusal_words(NO_ANSWER)['detail']}"
    many = ", ".join(f"'Q{chr(65 + n)}Z'" for n in range(21))
    done = len(host.done)
    over = ask(f"SELECT count(*) FROM price WHERE symbol IN ({many})")
    assert over["notes"][0] == refusal_words("asked_names.too_many_to_fetch")["detail"]
    assert len(host.done) == done
    workspace = host.workspace_session.workspace
    set_network_access(workspace, enabled=False, now=NOW)
    off = ask("SELECT count(*) FROM price WHERE symbol = 'HRB'")
    told = refusal_words("asked_names.network_not_allowed", workspace=workspace, now=NOW)
    assert off["notes"][0] == told["detail"]
    assert [one["code"] for one in off["person_questions"]] == ["network.asked_prices"]
    filed = ask("SELECT form FROM filing WHERE symbol = 'VTI'")  # whose price stands here
    assert filed["notes"][0] == told["detail"] and filed["person_questions"]

    source = f"SELECT symbol, day, close FROM price WHERE symbol = 'KO' AND day = DATE '{FRIDAY}'"

    def read_table(*, statement: str, to: Path, **_asked: Any) -> dict[str, Any]:
        assert statement == source
        rows = pa.table({"symbol": ["KO"], "day": [FRIDAY], "close": [70.0]})
        pq.write_table(rows, to)
        return {
            "through": FRIDAY.isoformat(),
            "columns": [{"name": name, "known": 0, "hides": []} for name in rows.column_names],
            "notes": [],
        }

    monkeypatch.setattr(history, "read_table", read_table)
    monkeypatch.setattr(tool_calls, "holdout_query_notice", lambda *_: "Held days notice.")
    # The stand-in opens history directly, before workspace initialization creates its blob store.
    (history.data_root() / "blobs").mkdir(parents=True, exist_ok=True)
    for request in (_table(source, save_as="fridays-rows"), _table("fridays-rows")):
        asked = PortfolioResearchOperationRequest(**request)
        with tracking_price_reads() as read:
            answer = tool_calls.route(WorkspaceOperationCall(host, asked, "EXTERNAL_AUTOMATION"))
        assert answer["status"] == "ANALYZE_TABLE", answer
        assert read.days == (FRIDAY, FRIDAY)
        assert answer["warnings"][0] == {
            "code": "research_holdout.query_notice",
            "detail": "Held days notice.",
        }


@dataclass(frozen=True)
class WarningCase:
    name: str
    request: dict[str, Any]
    path: tuple[str | int, ...]
    qualifies: Callable[[Any], bool]


def _table(source: str, steps: Sequence[dict[str, Any]] = (), **more: Any) -> dict[str, Any]:
    return {"operation": "ANALYZE_TABLE", "rows_from": source, "steps": steps, **more}


def _warning(code: str) -> Callable[[Any], bool]:
    return lambda rows: any(row["code"] == code and row["detail"] for row in rows)


def _check(name: str, state: str) -> Callable[[Any], bool]:
    return lambda rows: any(
        (row["name"], row["state"]) == (name, state) and row["reason"] for row in rows
    )


def _delivered_positions() -> dict[str, Any]:
    """One final delivery in the History listing read by the tools."""
    return {
        "entries": [
            {
                "strategy_package_id": "trend",
                "checkpoint_hash": "blake3:" + "1" * 64,
                "final_delivery": True,
                "positions_session": "2026-12-22",
                "recorded_at": "2026-12-21T22:00:00+00:00",
                "book": {"update_publication_hash": "2" * 64},
            }
        ],
        "blocked_entries": [],
    }


def _test_inputs(monkeypatch: pytest.MonkeyPatch, live: LocalPortfolioWebSession) -> None:
    """Feed the Host deterministic data at the market-read boundary, leaving tool work live."""
    calendar = exchange_calendar("XNYS")
    sessions = np.asarray(
        calendar.sessions_in_range(date(2025, 6, 2), date(2025, 12, 31)).values,
        dtype="datetime64[D]",
    )
    closes = np.exp(np.cumsum(0.002 + 0.015 * np.sin(np.arange(len(sessions)))))
    names = np.array([f"N{at:02}" for at in range(36)])
    days = sessions[:12]
    signal = np.tile(np.arange(len(names), dtype=float), len(days))
    before = calendar.session_close(days[0].item()).to_pydatetime()
    filed = datetime.fromisoformat(f"{days[0]}T16:18:00-04:00")
    after_close = int(filed > before)
    assert after_close == 1
    base = {
        "day": TableColumn(np.repeat(days, len(names))),
        "symbol": TableColumn(np.tile(names, len(days))),
        "sector": TableColumn(np.where(signal >= 18, "Technology", "Utilities")),
        "signal": TableColumn(signal),
        "before_filing": TableColumn(signal, known=after_close),
        "after_3": TableColumn(signal / 10_000, known=3, spans=3),
    }
    plain = {name: column for name, column in base.items() if name not in {"signal", "after_3"}}
    alternating = np.repeat(np.arange(len(days)) % 2 == 0, len(names))
    rotating = {**base, "sector": TableColumn(np.where(alternating, "Technology", "Utilities"))}
    file_columns = {
        **base,
        **{
            f"file_column_{at}": TableColumn(signal, known=None, hides=("told_by_file",))
            for at in range(70)
        },
    }

    def rows(operations: object, source: str, **asked: Any) -> TableRows:
        if source in {"retained", "retained-copy", "joined-copy"}:
            return tool_calls.rows_of(operations, source, **asked)
        if asked.get("roster_days"):
            roster_days = np.asarray(asked["roster_days"], dtype="datetime64[D]")
            roster_names = np.asarray(asked["roster_names"], dtype=str)
            symbols = np.tile(roster_names, len(roster_days))
            return TableRows(
                {
                    "day": TableColumn(np.repeat(roster_days, len(roster_names))),
                    "symbol": TableColumn(symbols),
                    "listing_id": TableColumn(np.char.add("listing-", symbols)),
                },
                roster_days,
                {"from": source, "do": []},
                str(days[-1]),
                listing_matches={one: (f"listing-{one}",) for one in asked["resolve_names"]},
            )
        columns = {
            "wide": file_columns,
            "plain": plain,
            "rotating": rotating,
            "external": {**base, "file_column_0": file_columns["file_column_0"]},
        }.get(source, base)
        through = None if source == "plain" else str(days[-1])
        return TableRows(columns, days, {"from": source, "do": []}, through)

    def bars(
        _operations: object,
        asked: Sequence[str],
        first: date,
        last: date,
        *,
        include_prices: bool = False,
        listing_ids: Sequence[str] = (),
        ahead: int = 0,
    ) -> TableBars:
        assert (first, last) == (days[0].item(), days[-1].item())
        if include_prices:
            assert asked == listing_ids and ahead == 0
        else:
            assert list(asked) == names.tolist() and ahead == 3
        trading_days = sessions[: len(days) + ahead]
        prices = np.ones((len(trading_days), len(asked)), dtype=bool)
        zeros = np.zeros(prices.shape)
        return TableBars(
            zeros, zeros, np.zeros(len(trading_days)), 0, prices, trading_days, str(days[-1])
        )

    def courses(_operations: object, asked: Sequence[str], **_named: Any) -> tuple[Course, ...]:
        answer = []
        for at, name in enumerate(asked):
            short, live = name == "NEW", name == "book"
            days = sessions[-8:] if short else sessions
            worth = closes[-len(days) :] ** (1 + 0.15 * at)
            answer.append(
                Course(
                    name,
                    "BOOK" if live else "SHARE",
                    name,
                    "OPEN" if live else "CLOSE",
                    days,
                    worth[:, None],
                    closes[-len(days) :],
                    lived=sessions[-20].item() if live else None,
                    cost="5" if live else None,
                )
            )
        return tuple(answer)

    def brought(asked: Sequence[str], **_options: Any) -> dict[str, Brought]:
        return {
            name: {
                "NEW": Brought("NEW", apart=True, first=sessions[-8].item(), fetched_now=True),
            }.get(name, Brought(name, listed=True, first=sessions[0].item()))
            for name in asked
        }

    monkeypatch.setattr(tool_calls, "bring", brought)
    operations = live.operations
    assert operations is not None and operations.activations is not None
    running = ResearchWorkspaceDecisionUpdate(
        strategy_package_id="trend",
        checkpoint_hash="blake3:" + "1" * 64,
        strategy_package_hash="blake3:" + "0" * 64,
    )
    monkeypatch.setattr(
        operations,
        "workspace_manifest",
        operations.workspace_manifest.model_copy(update={"decision_updates": (running,)}),
    )
    monkeypatch.setattr(operations.activations, "running", lambda *_: ("trend",))
    monkeypatch.setattr(ResearchHistory, "listing", lambda *_args, **_how: _delivered_positions())
    monkeypatch.setattr(
        ResearchHistory,
        "checkpoint",
        lambda _, key: SimpleNamespace(entry=key, history_hash=key, activated_at=NOW),
    )
    monkeypatch.setattr(company_days, "published_update", lambda *_: {})
    monkeypatch.setattr(
        tool_calls,
        "READERS",
        {
            **tool_calls.READERS,
            "courses": courses,
            "table_rows": rows,
            "table_bars": bars,
            "book_now": lambda _, **__: BookNow(sessions[-1].item(), "book", {}),
            "last_filings": lambda *_: (),
        },
    )


def _observes(answer: dict[str, Any], case: WarningCase) -> bool:
    value: Any = answer
    for key in case.path:
        try:
            value = value[key]
        except (KeyError, IndexError, TypeError):
            return False
    return case.qualifies(value)


@pytest.mark.proves("product_host.bounded_tool_answers_carry_their_limits")
def test_bounded_answers_name_where_a_conclusion_can_go_wrong(
    live: LocalPortfolioWebSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    request: pytest.FixtureRequest,
) -> None:
    """The command's first answer carries its limitations under each synthetic condition."""
    _test_inputs(monkeypatch, live)
    request_file = tmp_path / "request.json"

    def ask(document: dict[str, Any], language: str = "en") -> dict[str, Any]:
        capsys.readouterr()
        entry.main(
            [
                "--workspace",
                str(live.workspace),
                "--view",
                "compact",
                "--lang",
                language,
                *request_line(document, request_file),
            ]
        )
        printed = capsys.readouterr().out.strip()
        assert len(printed.encode("utf-8")) <= COMPACT_ANSWER_BYTES
        request.node.user_properties.append(("wire_utf8_bytes", len(printed.encode("utf-8"))))
        return json.loads(printed)

    sort = {"do": "sort", "by": "signal", "groups": 2, "outcome": "after_3"}
    sorted_table = _table("roster", [sort])
    compare = {"operation": "ANALYZE_COMPARE", "names": ["AAA", "BBB"]}
    look = {"operation": "ANALYZE_LOOK"}
    stale = _warning("kept_table_predates_market_data")
    overlap = _warning("overlapping_forward_returns")
    join = {"do": "transform", "join": {"table": "retained", "columns": ["signal"]}}
    fresh_name = look | {"names": ["NEW"]}
    short_history = WarningCase(
        "fresh name lacks an annual swing",
        fresh_name,
        ("data", "lacks"),
        lambda rows: any(
            (row["name"], row["figure"], row["has"]) == ("NEW", "volatility_annualized", 8)
            and row["needs"]
            for row in rows
        ),
    )
    cases = (
        WarningCase(
            "short verdict", compare, ("data", "subjects", 1, "verdict"), lambda x: x == "too short"
        ),
        WarningCase(
            "survivors",
            _table("roster"),
            ("data", "deceives"),
            lambda x: catalog_words()["workbench.tools.table_not_each_days_list"]["en"] in x,
        ),
        WarningCase("overlap", sorted_table, ("data", "warnings"), overlap),
        WarningCase(
            "new forward column",
            _table("plain", [{"do": "transform", "after": [3]}]),
            ("data", "warnings"),
            overlap,
        ),
        WarningCase("kept forward column", _table("retained"), ("data", "warnings"), overlap),
        WarningCase(
            "expected names",
            _table("roster", [{"do": "describe", "expected": ["N00", "ABSENT"]}]),
            ("data", "found", 0, "coverage", "missing", "NO_ROW", "names"),
            lambda x: x == ["ABSENT"],
        ),
        WarningCase(
            "after-close filing",
            _table("roster", [sort | {"by": "before_filing"}]),
            ("data", "failure_code"),
            lambda x: x == "table.driver_known_later",
        ),
        WarningCase("earlier looks", sorted_table, ("data", "looks"), lambda x: x >= 2),
        WarningCase(
            "one industry", sorted_table, ("data", "checks"), _check("top_group_industry", "failed")
        ),
        WarningCase(
            "industry changes between formation dates",
            _table("rotating", [sort]),
            ("data", "checks"),
            lambda rows: any(
                row["name"] == "top_group_industry"
                and row["state"] == "passed"
                and ("individual dates" in row["reason"] or "单个形成日" in row["reason"])
                for row in rows
            ),
        ),
        WarningCase(
            "check skipped",
            sorted_table,
            ("data", "checks"),
            _check("factor_adjustment", "not_run"),
        ),
        WarningCase(
            "warning survives truncation",
            _table("wide"),
            ("data", "warnings"),
            _warning("external_trials_not_counted"),
        ),
        WarningCase("saved table", _table("retained"), ("data", "warnings"), stale),
        WarningCase(
            "joined stale rows",
            _table("plain", [join], save_as="joined-copy"),
            ("data", "warnings"),
            stale,
        ),
        WarningCase("resaved joined rows", _table("joined-copy"), ("data", "warnings"), stale),
        WarningCase("resaved held rows", _table("retained-copy"), ("data", "warnings"), stale),
        WarningCase(
            "fresh short history",
            fresh_name,
            ("data", "subjects", 0, "fetched_now"),
            lambda x: x is True,
        ),
        WarningCase(
            "external trials",
            _table("external"),
            ("data", "warnings"),
            _warning("external_trials_not_counted"),
        ),
        WarningCase(
            "share direction",
            {"operation": "ANALYZE_FORETELL", "names": ["AAA"]},
            ("data", "deceives"),
            lambda x: any("rises or falls is not foretold" in y for y in x),
        ),
        WarningCase(
            "young strategy",
            look | {"names": ["book"], "since": "2025-01-01"},
            ("data", "warnings"),
            _warning("live_history_under_one_year"),
        ),
    )
    saved = ask(_table("roster", save_as="retained"))
    assert saved["data"]["table"]["kept"] == "SEVEN_DAYS", saved
    assert saved["data"]["looks"] is None
    assert not stale(saved["data"]["warnings"])
    opened = history.opened_log()
    assert opened is not None
    log, workspace = opened
    started = log.clock()
    log.record(
        "admission",
        ("workspace", workspace),
        {
            "dataset": "market",
            "provider": "synthetic",
            "rows": {"bars": 1},
            "parts": [{"part": "bars", "min_known_asof_us": started, "max_known_asof_us": started}],
        },
        phase="completed",
        started_us=started,
    )
    log.flush()
    copied = ask(_table("retained", save_as="retained-copy"))
    assert copied["data"]["table"]["kept"] == "SEVEN_DAYS", copied
    assert not stale(ask(_table("plain"))["data"]["warnings"])
    missing = {}
    for case in cases:
        request.node.user_properties.append(("wire_case", case.name))
        result = ask(case.request)
        observed = (case, short_history) if case.name == "fresh short history" else (case,)
        for signal in observed:
            if not _observes(result, signal):
                missing[signal.name] = result.get("data")
                continue
            muted = deepcopy(result)
            parent: Any = muted
            for key in signal.path[:-1]:
                parent = parent[key]
            field = signal.path[-1]
            if field in {"warnings", "checks", "lacks", "deceives"}:
                rows = parent[field]
                at = next(index for index, row in enumerate(rows) if signal.qualifies([row]))
                rows.pop(at)
            else:
                parent.pop(field)
            assert not _observes(muted, signal), signal.name
        if case.name in {"new forward column", "kept forward column"}:
            assert result["data"]["table"]["columns"]["after_3"]["spans"] == 3
            assert result["data"]["looks"] is None
        if case.name == "warning survives truncation":
            assert any(
                path.startswith(("deceives.", "table.columns."))
                for path in result["omitted_sections"]
            ), case.name
    assert not missing, missing
    for case in (one for one in cases if one.path[-1] in {"warnings", "checks"}):
        request.node.user_properties.append(("wire_case", f"{case.name} (zh)"))
        result = ask(case.request, "zh")
        assert _observes(result, case), case.name
        messages = result["data"][case.path[-1]]
        assert all(
            any("一" <= char <= "鿿" for char in row.get("detail", row.get("reason", "")))
            for row in messages
        ), case.name


@pytest.mark.proves("product_host.questions_sent_together_are_all_answered")
def test_a_tool_that_needs_a_part_of_a_package_waits_while_another_imports_it_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One thread runs a package's first lines, which import a part of it; a second asks for that
    part by its own name. Python refuses one of the two, as it did when three questions were sent
    together to a Host that had just started."""
    (tmp_path / "ring").mkdir()
    lines = "import time, ring_began", "ring_began.set()", "time.sleep(0.5)", "import ring.part"
    (tmp_path / "ring/__init__.py").write_text("\n".join(lines), encoding="utf-8")
    (tmp_path / "ring/part.py").write_text("WHOLE = True\n", encoding="utf-8")
    began = Event()
    monkeypatch.setitem(sys.modules, "ring_began", SimpleNamespace(set=began.set))
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setitem(tool_calls._LIBRARIES, "look", ("ring",))
    monkeypatch.setitem(tool_calls._LIBRARIES, "relate", ("ring.part",))

    def ask(tool: str) -> str:
        assert tool == "look" or began.wait(30)
        return tool_calls._work_of(tool).__name__

    try:
        with ThreadPoolExecutor(2) as askers:
            found = list(askers.map(ask, ("look", "relate")))
        assert found == [f"alphalattice.tools.{tool}.work" for tool in ("look", "relate")]
        assert sys.modules["ring"].part.WHOLE
    finally:
        for name in ("ring", "ring.part"):
            sys.modules.pop(name, None)


@pytest.mark.proves("product_host.questions_sent_together_are_all_answered")
def test_every_library_a_tool_imports_late_is_named_with_it() -> None:
    packages = ("scipy", "statsmodels", "sklearn", "pandas")
    for folder in Path(work.__file__).parents[1].iterdir():
        late = {
            node.module or "" if isinstance(node, ast.ImportFrom) else node.names[0].name
            for path in folder.glob("*.py")
            for inner in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(inner, ast.FunctionDef)
            for node in ast.walk(inner)
            if isinstance(node, ast.Import | ast.ImportFrom)
        }
        wanted = {one for one in late if one.partition(".")[0] in packages}
        lacked = wanted - set(tool_calls._LIBRARIES.get(folder.name, ()))
        assert not lacked, f"{folder.name} imports {lacked} late: name it in _LIBRARIES"


@pytest.mark.proves("product_host.a_tools_answer_has_one_form")
@pytest.mark.parametrize("check", ["one selection", "no prices"])
def test_look_book_uses_one_delivery_without_a_price_request(day, monkeypatch, check):
    """The first holdings answer needs one choice and no index on a restored workspace."""
    chosen, prices = [], []

    def listing(*, limit):
        assert limit is None
        chosen.append("delivery")
        return _delivered_positions()

    day.host.activations = None
    day.host.workspace_manifest = SimpleNamespace(decision_updates=())
    day.host.todays = {}
    day.host._research_history = lambda: SimpleNamespace(
        listing=listing, checkpoint=lambda _: SimpleNamespace(activated_at=None)
    )

    def book(_operations, *, read_book):
        delivery = read_book()
        return BookNow(date(2026, 12, 22), "day", {"KO": 1.0}, "Trend", delivery.in_use)

    def courses(_operations, _names, *, read_book):
        read_book()
        raise tool_calls.NotHeld("analysis.strategy_without_a_day", asked="book")

    def bring(names, **asked):
        prices.extend(names)
        return _all_held(names, **asked)

    monkeypatch.setattr(company_days, "published_update", lambda *_: {})
    monkeypatch.setattr(tool_calls, "prepared_index", lambda _: None)
    monkeypatch.setattr(tool_calls, "bring", bring)
    monkeypatch.setattr(
        tool_calls, "READERS", {**tool_calls.READERS, "courses": courses, "book_now": book}
    )
    request = PortfolioResearchOperationRequest(operation="ANALYZE_LOOK", names=("book",))
    answer = tool_calls.route(WorkspaceOperationCall(day.host, request, "HUMAN"))

    assert answer["basis"] == "POSITIONS"
    if check == "one selection":
        assert chosen == ["delivery"]
    else:
        assert prices == []


@pytest.mark.proves("product_host.a_tools_answer_has_one_form")
def test_a_share_leaves_a_stopped_and_unreadable_book_unread(day, monkeypatch):
    """The share's answer is whole even when the stopped book could not be read."""
    days = np.arange(np.datetime64("2025-12-29"), np.datetime64("2026-01-09"))
    reads = []

    def listing(*, limit):
        reads.append(limit)
        return {
            "entries": [],
            "blocked_entries": [{"failure_code": "research_history.entry_unreadable"}],
        }

    day.host.activations = None
    day.host.workspace_manifest = SimpleNamespace(decision_updates=())
    day.host.goals = SimpleNamespace(first_use=lambda: None, preparation_completed=lambda: True)
    day.host._research_history = lambda: SimpleNamespace(listing=listing, checkpoint=lambda _: None)
    monkeypatch.setattr(tool_calls, "bring", _all_held)
    monkeypatch.setattr(
        tool_calls,
        "READERS",
        {
            **tool_calls.READERS,
            "courses": lambda _host, names, **_: tuple(
                _course(name, "SHARE", days) for name in names
            ),
            "last_filings": lambda *_: (),
            "market_quote": lambda *_args, **_kwargs: None,
        },
    )

    answer, whole = tool_calls._worked_out(
        day.host,
        "look",
        ("courses", "book_now", "last_filings", "market_quote"),
        {"names": ("KO",)},
        "HUMAN",
    )

    assert [one["name"] for one in answer["subjects"]] == ["KO"]
    assert reads == []
    assert whole


@pytest.mark.proves("product_host.a_tools_answer_has_one_form")
def test_a_verdict_on_an_account_is_asked_of_both_readings_of_its_payments(day, monkeypatch):
    """Both readings end at one return, by a tenth or a fifth on the first day, and the verdict
    hangs on that day: none is told. A gap concludes nothing of an account with payments. A
    question of listed shares alone opens no file reader."""
    days = np.arange(np.datetime64("2025-12-29"), np.datetime64("2026-01-02"))
    columns = {
        "day": TableColumn(days, None),
        "account_value": TableColumn(np.array([100.0, 220.0, 440 * 12 / 13, 440 * 12 / 13]), None),
        "deposit": TableColumn(np.array([0.0, 100.0, 220.0, 0.0]), None),
    }
    opened = []

    def courses(_operations, names, read_file=None, **_):
        found = [_course(name, "SHARE", days) for name in names]
        opened.append(read_file is not None)
        if read_file is not None:
            own = read_file(own_file("mine.csv"))
            found[0] = replace(found[0], kind="FILE", worth=own.worth[:, None], own=own.read)
        return tuple(found)

    asked = []

    def answer(names, *, courses, say, bar, market_comparison=None):
        first, _other = courses(names)
        asked.append(first.worth[1, 0])
        said = {"verdict": "better" if first.worth[1, 0] > bar else "worse"}
        subjects = [Subject(first.name, first.title, {}, said), Subject("VTI", "VTI", {}, {})]
        return Told("told", "CLOSE_TO_CLOSE", subjects, [], [])

    monkeypatch.setattr(compare_work, "answer", answer)
    monkeypatch.setattr(tool_calls, "rows_of", lambda *_: TableRows(columns, days, {}, None))
    monkeypatch.setattr(tool_calls, "bring", _all_held)
    monkeypatch.setattr(tool_calls, "READERS", {**tool_calls.READERS, "courses": courses})

    def compare(*names, bar):
        given = {"names": names, "bar": bar}
        return tool_calls._worked_out(day.host, "compare", ("courses",), given, "HUMAN")[0]

    apart = compare("mine.csv", "VTI", bar=1.15)
    assert asked == pytest.approx([1.2, 1.1])
    assert "No lead" in apart["sentence"] and "before its row's move" in apart["sentence"]
    assert ("mine.csv", "return") in [(one["name"], one["figure"]) for one in apart["lacks"]]
    assert not any("verdict" in one for one in apart["subjects"])
    alike = compare("mine.csv", "VTI", bar=1.05)
    assert alike["subjects"][0]["verdict"] == "better"
    compare("KO", "VTI", bar=1.05)
    assert opened == [True, True, False] and len(asked) == 5
    pair, named = {"pair": ("mine.csv", "VTI")}, ("courses", "pair_look")
    gap = tool_calls._worked_out(day.host, "gap", named, pair, "HUMAN")[0]
    assert catalog_words()["analysis.file_doubt.no_gap"]["en"] in gap["sentence"]
    assert "before its row's move" in gap["sentence"]
    assert not any({"verdict", "ratio_broke"} & one.keys() for one in gap["subjects"])
