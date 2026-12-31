"""`data fetch`: a question's companies by symbol or name, those of a list told from it, the others
brought under the workspace's own network setting."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition import company_reports, data_question, tool_calls
from alphalattice.control.product_host.composition.operation_route_families import (
    WorkspaceOperationCall,
)
from alphalattice.control.workspace_runtime.network_access import set_network_access
from alphalattice.control.workspace_runtime.storage.readiness import WorkspaceReadinessRepository
from alphalattice.evidence.alternative_evidence.sources import admission
from alphalattice.evidence.alternative_evidence.sources.admission import (
    DEFAULT_SOURCE_CONSENT,
    REVOKED,
    HeldOfficialTransport,
    record_evidence_source_consent,
)
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.market_data_ops.sources.contracts import ProviderAdjustedClosePoint
from alphalattice.foundation.market_data_ops.sources.providers import HydrationEvidence
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.interface.local_application.answers import ANSWERS
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    RequestProvenance,
    worded_refusal,
)
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)
from tests.integration.alternative_evidence.runtime.test_company_figures import Served
from tests.integration.market_data_ops.runtime.test_asked_names import (
    NOW,
    Source,
    _hydrated,
    _list_of,
)

TEST_SOURCE = "src/alphalattice/control/product_host/composition/data_question.py"
JSON = "application/json"
FILED = {
    "RKLB": "Rocket Lab Corp",
    "GOOGL": "Alphabet Inc.",
    "GOOG": "Alphabet Inc.",
    "XYZ": "BLOCK, INC.",
    "HRB": "H&R BLOCK INC",
}


NUMBERED = {"APP": "0001751008", "RKLB": "0001819994"}


def _host(workspace: Path, provider: object | None) -> SimpleNamespace:
    entries = [
        SimpleNamespace(ticker=one, legal_name=name, cik=NUMBERED.get(one, "0000000001"))
        for one, name in (FILED | {"APP": "AppLovin Corp"}).items()
    ]
    return SimpleNamespace(
        workspace_session=SimpleNamespace(workspace=workspace),
        goals=SimpleNamespace(clock=lambda: NOW),
        review=SimpleNamespace(registry=SimpleNamespace(entries=entries, registry_hash="r1")),
        data_update=SimpleNamespace(provider=provider),
    )


def _fetch(host: SimpleNamespace, *companies: str, caller: str = "HUMAN") -> dict[str, Any]:
    request = SimpleNamespace(operation="DATA_FETCH", companies=companies)
    return data_question.route(SimpleNamespace(request=request, operations=host, caller=caller))


@pytest.fixture
def workspace(tmp_path: Path):
    folder = tmp_path / "workspace"
    history.open_history("w1", "workspace", folder, root=tmp_path / "data")
    try:
        yield folder
    finally:
        history.release_history()


@pytest.mark.proves("product_host.a_questions_companies_bring_their_prices")
def test_a_questions_companies_are_told_each_by_itself(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A list's own price is never fetched; every other company, by its symbol or its name, is
    brought or says why not, and none is sent for again."""
    manifest = _list_of(("KO",))
    _hydrated(MarketDataRepository(workspace), manifest)
    listed = [{"symbol": one, "source_memberships": []} for one in ("KO", "LATE")]
    approved = {"candidates": listed, "sources": []}
    monkeypatch.setattr(
        WorkspaceReadinessRepository,
        "load",
        lambda *_asked: SimpleNamespace(active_candidate_manifest_document=approved),
    )
    ask, reads = history.read_sql, []

    def read_sql(*, statement: str) -> dict[str, Any] | None:
        if "'SLOW'" in statement:
            raise DataError("another statement has the reader", code="experience.sql_busy")
        reads.append(statement)
        once = [["OLDX", "NEWA", "New A"], ["OLDX", "NEWB", "New B"]]
        return {"rows": once} if "'OLDX'" in statement else ask(statement=statement)

    monkeypatch.setattr(history, "read_sql", read_sql)
    source = Source()
    host = _host(workspace, source)
    asked = ("KO", "rocket lab", "VTI", "NOPE", "Alphabet", "Some Private Firm", "Block")
    asked += ("LATE", "OLDX")
    answer = _fetch(host, *asked)
    assert len(reads) == 1, "one read says who had another symbol before, whatever is asked"
    ANSWERS["DATA_FETCH"].model_validate(answer)
    by_name = {one["asked"]: one for one in answer["companies"]}
    assert [*by_name] == [*asked] and answer["through"] == "2026-08-03"
    assert {symbol for symbol, _ in source.asked} == {"RKLB", "VTI", "NOPE", "XYZ", "LATE"}
    late, (slow,) = by_name["LATE"], _fetch(host, "SLOW")["companies"]
    assert late["in_a_list"] and late["why"] == "asked_names.list_lacks"
    assert late["fetched_now"] and late["last_day"] == "2026-08-03"
    assert slow["why"] == "asked_names.lookup_busy"
    assert slow["ask_again_at"] == "2026-08-03T23:01:00+00:00"
    assert [one["symbol"] for one in by_name["OLDX"]["fits"]] == ["NEWA", "NEWB"]
    assert by_name["KO"]["in_a_list"] and by_name["KO"]["last_day"] == "2026-08-03"
    rocket = by_name["rocket lab"]
    assert (rocket["symbol"], rocket["name"], rocket["fetched_now"]) == (
        "RKLB",
        "Rocket Lab Corp",
        True,
    )
    assert not rocket["in_a_list"] and rocket["days_without_a_price"] == 0
    assert by_name["VTI"]["fetched_now"] and by_name["Block"]["symbol"] == "XYZ"
    assert by_name["NOPE"]["why"] == "asked_names.no_prices"
    assert [one["symbol"] for one in by_name["Alphabet"]["fits"]] == ["GOOGL", "GOOG"]
    assert by_name["Some Private Firm"]["why"] == "asked_names.no_such_company"

    source.asked.clear()
    again = _fetch(host, *asked)
    assert not source.asked and not any(one.get("fetched_now") for one in again["companies"])
    assert again["companies"][3]["why"] == "asked_names.no_prices"


@pytest.mark.proves("product_host.a_questions_companies_bring_their_prices")
def test_a_busy_source_says_when_to_ask_again(workspace: Path) -> None:
    """A workspace with no list yet answers too; a company the source turned away names a time."""
    source = Source()
    source.busy.add("RKLB")
    (told,) = _fetch(_host(workspace, source), "RKLB")["companies"]
    assert (told["why"], told["ask_again_at"]) == (
        "asked_names.source_busy",
        "2026-08-03T23:05:00+00:00",
    )


@pytest.mark.proves("product_host.an_asked_share_keeps_its_market_day_and_quote_unit")
def test_an_asked_share_uses_its_market_day_and_quote_unit(workspace: Path) -> None:
    """A market day's bar is still absent during the session and a halt leaves a gap."""

    class OverseasSource(Source):
        def fetch_hydration(
            self, *, listing_id: str, provider_symbol: str, start: date, end: date
        ) -> HydrationEvidence:
            del start
            self.asked.append((provider_symbol, end))
            unit, days = {
                "0700.HK": ("HKD", ("2026-08-04", "2026-08-06")),
                "7203.T": ("JPY", ("2026-08-06",)),
                "VOD.L": ("GBp", ("2026-08-06",)),
                "WRONG.L": ("GBP", ("2026-08-06",)),
            }[provider_symbol]
            return HydrationEvidence(
                daily_rows=tuple(
                    {
                        "session_date": day,
                        "open": 100.0,
                        "high": 102.0,
                        "low": 98.0,
                        "close": 101.0,
                        "volume": 1_000,
                        "split_ratio": 0.0,
                        "cash_dividend": 0.0,
                        "capital_gain": 0.0,
                    }
                    for day in days
                ),
                actions=(),
                adjusted_closes=tuple(
                    ProviderAdjustedClosePoint(
                        listing_id, self.name, date.fromisoformat(day), 101.0
                    )
                    for day in days
                ),
                quote_unit=unit,
            )

    source = OverseasSource()
    host = _host(workspace, source)
    host.goals.clock = lambda: NOW.replace(day=7, hour=8)
    host.execute = lambda request, caller: data_question.route(
        WorkspaceOperationCall(host, request, caller)
    )
    look = PortfolioResearchOperationRequest(operation="ANALYZE_LOOK", names=("VOD.L",))
    looked = tool_calls.route(WorkspaceOperationCall(host, look, "HUMAN"))
    (subject,) = looked["subjects"]
    assert looked["status"] == "ANALYZE_LOOK"
    assert (subject["market_quote"]["price"], subject["market_quote"]["quote_unit"]) == (
        101.0,
        "GBp",
    )
    assert "101.0 GBp" in looked["sentence"]
    assert source.asked == [("VOD.L", date(2026, 8, 6))]
    answer = _fetch(host, "0700.hk", "7203.T", "VOD.L", "WRONG.L", "0700.XX")
    ANSWERS["DATA_FETCH"].model_validate(answer)
    hk, jp, uk, wrong, absent = answer["companies"]
    thursday = date(2026, 8, 6)
    assert set(source.asked) == {
        ("0700.HK", thursday),
        ("7203.T", thursday),
        ("VOD.L", thursday),
        ("WRONG.L", thursday),
    }
    assert (hk["market"], hk["currency"], hk["days_without_a_price"]) == ("XHKG", "HKD", 1)
    assert (jp["market"], jp["currency"], jp["closed_at"]) == (
        "XTKS",
        "JPY",
        "2026-08-06T06:30:00+00:00",
    )
    assert (uk["market"], uk["currency"], uk["quote_scale"], uk["closed_at"]) == (
        "XLON",
        "GBP",
        0.01,
        "2026-08-06T15:30:00+00:00",
    )
    assert uk["price_basis"] == "split_adjusted"
    assert wrong["why"] == "asked_names.prices_unusable"
    assert absent["why"] == "asked_names.no_such_company"
    price = history.read_sql(
        statement="SELECT symbol, day, close FROM price WHERE symbol = 'VOD.L'"
    )
    assert price is not None and price["rows"] == [["VOD.L", "2026-08-06", 101.0]]


@pytest.mark.proves("product_host.a_questions_companies_bring_their_prices")
def test_the_network_setting_alone_lets_a_question_fetch(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Where nobody set it, or the person turned it off, nothing is sent, the one question names
    the prices and no filing, and a name held already is told; a session that may only read is
    given the command."""
    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    host = _host(workspace, None)
    for setting in (None, False):
        if setting is not None:
            set_network_access(workspace, enabled=setting, now=NOW)
        stopped = worded_refusal(_fetch(host, "RKLB"), workspace=workspace, now=NOW)
        assert stopped["failure_code"] == "asked_names.network_not_allowed"
        (question,) = stopped["person_questions"]
        assert question["code"] == "network.asked_prices"
        assert "Yahoo" in question["words"] and "no filing" in question["words"]
    assert not (workspace / "asked-names.duckdb").exists()
    _fetch(_host(workspace, Source()), "VTI")
    stopped = _fetch(host, "VTI", "RKLB", "Alphabet")
    held, owed, several = stopped["companies"]
    assert stopped["failure_code"] == "asked_names.network_not_allowed"
    assert held["last_day"] == "2026-08-03" and "why" not in held
    assert owed["why"] == stopped["failure_code"]
    assert several["why"] == "asked_names.several_fit"

    sent = REQUEST_PROVENANCE.set(RequestProvenance(reads_only=True))
    try:
        stopped = _fetch(host, "RKLB", "Rocket Lab")
    finally:
        REQUEST_PROVENANCE.reset(sent)
    assert stopped["failure_code"] == "asked_names.session_reads_only"
    assert stopped["command"] == "alphalattice data fetch RKLB"


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What is asked of the SEC, which answers for every company but RKLB."""
    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    sent: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request.url.path)
        if "1819994" in request.url.path:
            return httpx.Response(503)
        served = Served().get(str(request.url), maximum_bytes=32_000_000)
        return httpx.Response(200, content=served.content, headers={"Content-Type": JSON})

    def client(admitted: Any, **given: Any) -> HeldOfficialTransport:
        wire = httpx.MockTransport(answer)
        return HeldOfficialTransport(admitted, transport=wire, sleeper=lambda _s: None, **given)

    monkeypatch.setattr(admission, "HeldOfficialTransport", client)
    return sent


@pytest.mark.proves("product_host.a_questions_companies_bring_their_prices")
@pytest.mark.parametrize(
    ("caller", "reads_only"),
    [("AGENT", True), ("SERVICE_AUTOMATION", False)],
    ids=["a-session-that-reads", "the-service-itself"],
)
def test_who_may_only_read_sends_for_no_reports_where_every_price_stands(
    workspace: Path, sent: list[str], caller: str, reads_only: bool
) -> None:
    """Prices and filings are both agreed to and no price is owed: the reports still are, so the
    prices are told and the command brings the rest. A company with no price has none to bring."""
    set_network_access(workspace, enabled=True, now=NOW)
    source = Source()
    host = _host(workspace, source)
    _fetch(host, "APP", "VTI", "NOPE")
    record_evidence_source_consent(workspace, replace(DEFAULT_SOURCE_CONSENT, actor="HUMAN"))
    source.asked.clear()
    given = REQUEST_PROVENANCE.set(RequestProvenance(reads_only=reads_only))
    try:
        stopped = _fetch(host, "applovin", "VTI", "NOPE", caller=caller)
        nothing = _fetch(host, "NOPE", caller=caller)
    finally:
        REQUEST_PROVENANCE.reset(given)
    assert not sent and not source.asked
    assert stopped["failure_code"] == "asked_names.session_reads_only"
    assert stopped["command"] == "alphalattice data fetch APP VTI"
    held = stopped["companies"][0]
    assert held["last_day"] == "2026-08-03" and not {"why", "reports"} & {*held}
    assert nothing["status"] == "PRICES_ASKED"
    assert _fetch(host, "APP")["companies"][0]["reports"]["read_now"] and sent


@pytest.mark.proves("product_host.a_questions_companies_bring_their_prices")
def test_a_company_brings_its_reports_once_the_person_agreed_to_filings(
    workspace: Path, sent: list[str]
) -> None:
    """The yes to prices reads no filing. Once filings are agreed to, a company's come with its
    prices and are not read again; one the SEC does not answer for keeps its prices and says so;
    and once the yes is taken back nothing more is sent."""
    set_network_access(workspace, enabled=True, now=NOW)
    host = _host(workspace, Source())

    def reports() -> list[dict[str, Any]]:
        return [one["reports"] for one in _fetch(host, "APP", "RKLB", "VTI")["companies"]]

    assert [one["why"] for one in reports()] == [company_reports.NOT_OPEN] * 2 + [
        company_reports.NOT_A_FILER
    ]
    assert not sent
    record_evidence_source_consent(workspace, replace(DEFAULT_SOURCE_CONSENT, actor="HUMAN"))
    app, rocket, fund = reports()
    assert app["read_now"] and app["new_figures"] > 0 and app["new_filings"] > 0
    assert (rocket["why"], fund["why"]) == (company_reports.NO_ANSWER, company_reports.NOT_A_FILER)
    quarter = "SELECT count(*) FROM figure WHERE symbol = 'APP' AND figure = 'revenue'"
    assert history.read_sql(statement=quarter)["rows"][0][0] > 0
    sent.clear()
    assert reports()[0] == {"read_now": False, "never_reported": app["never_reported"]}
    assert not any("1751008" in path for path in sent)
    record_evidence_source_consent(workspace, replace(DEFAULT_SOURCE_CONSENT, actor=REVOKED))
    sent.clear()
    assert reports()[1]["why"] == company_reports.NOT_OPEN and not sent


@pytest.mark.proves("product_host.a_question_on_reports_says_how_far_they_are_read")
def test_an_answer_on_reports_says_how_far_the_list_is_read(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a statement that names a view of reports is told so: that nothing is read before the
    person's yes, then how far the reading is, and nothing once it is done or no list is there."""
    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    told, task = data_question.told, SimpleNamespace(done=False)
    reading = SimpleNamespace(
        task=lambda: task,
        followed=lambda one: one.done,
        companies=lambda: ["KO"],
        stands=(120, 498),
    )
    host = _host(workspace, None)
    host.reported_figures = SimpleNamespace(command=reading)
    asked = "SELECT symbol, value FROM Figure"
    told(host, asked)  # the companies' names are told once
    assert told(host, "SELECT day FROM price") is None
    assert "until the person agrees" in str(told(host, asked))
    record_evidence_source_consent(workspace, replace(DEFAULT_SOURCE_CONSENT, actor="HUMAN"))
    set_network_access(workspace, enabled=True, now=NOW)
    assert re.findall(r"\d+", str(told(host, asked))) == ["120", "498"]
    reading.stands = None
    assert "not all read yet." in str(told(host, "SELECT count(*) FROM filing"))
    assert told(host, "SELECT config FROM figures") is None
    task.done = True
    assert told(host, asked) is None
    reading.task = lambda: None
    assert "not all read yet" in str(told(host, asked))
    reading.companies = list
    assert told(host, asked) is None
