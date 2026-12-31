"""`data fetch`: a question's companies by symbol or name, those of a list told from it, the others
brought under the workspace's own network setting."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from functools import partial
from pathlib import Path
from threading import Event
from types import MappingProxyType, SimpleNamespace
from typing import Any, cast
from unittest.mock import Mock

import httpx
import numpy as np
import pytest

from alphalattice.capabilities.data import calendar, market_days
from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.environment import held_offline
from alphalattice.control.product_host.composition import company_reports, data_question, tool_calls
from alphalattice.control.product_host.composition.operation_route_families import (
    WorkspaceOperationCall,
)
from alphalattice.control.product_host.maintenance.data_update import WorkspaceDataUpdateApplication
from alphalattice.control.workspace_runtime.network_access import CONTROL_PATH, set_network_access
from alphalattice.control.workspace_runtime.storage.readiness import WorkspaceReadinessRepository
from alphalattice.evidence.alternative_evidence.sources import admission
from alphalattice.evidence.alternative_evidence.sources.admission import (
    DEFAULT_SOURCE_CONSENT,
    REVOKED,
    HeldOfficialTransport,
    evidence_source_consent,
    record_evidence_source_consent,
)
from alphalattice.foundation.data_layer import history, sql_read
from alphalattice.foundation.data_layer.calls import tracking_price_reads
from alphalattice.foundation.market_data_ops.runtime import asked_names
from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
    ProviderAdjustedClosePoint,
)
from alphalattice.foundation.market_data_ops.sources.manifest import COMPANY, FUND
from alphalattice.foundation.market_data_ops.sources.payouts import Repeat, naming
from alphalattice.foundation.market_data_ops.sources.providers import (
    HydrationEvidence,
    YFinanceMarketDataProvider,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.interface.local_application.answers import ANSWERS
from alphalattice.interface.local_application.cli_contract import (
    ANSWER_LANGUAGE,
    REQUEST_PROVENANCE,
    RequestProvenance,
    worded,
    worded_refusal,
)
from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)
from alphalattice.markets import asked_market
from alphalattice.protocols.plugin_contract.readers import NotHeld, TableRows
from tests.integration.alternative_evidence.runtime.test_company_figures import Served
from tests.integration.market_data_ops.runtime.test_asked_names import (
    NOW,
    Source,
    _hydrated,
    _list_of,
    _Turn,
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
REGISTER = {"0": {"cik_str": 1751008, "ticker": "APP", "title": "AppLovin Corp"}}


class Asked(Source):
    """A source of the person's own, which reaches the network."""

    fetches_locally = False


class Shipped(Asked, YFinanceMarketDataProvider):
    """The shipped source, which needs no key."""


class _Answered(list[tuple[str, str]]):
    """The person's answers to registered questions, the newest first, as their store tells them."""

    def standing(self, codes: Iterable[str]) -> list[SimpleNamespace]:
        """Those to these questions."""
        return [
            SimpleNamespace(code=code, request={"choice": choice})
            for code, choice in self
            if code in codes
        ]


def _host(workspace: Path, provider: object | None) -> SimpleNamespace:
    entries = [
        SimpleNamespace(ticker=one, legal_name=name, cik=NUMBERED.get(one, "0000000001"))
        for one, name in (FILED | {"APP": "AppLovin Corp"}).items()
    ]
    return SimpleNamespace(
        workspace_session=SimpleNamespace(workspace=workspace),
        goals=SimpleNamespace(clock=lambda: NOW, store=SimpleNamespace(decisions=_Answered())),
        review=SimpleNamespace(registry=SimpleNamespace(entries=entries, registry_hash="r1")),
        data_update=SimpleNamespace(provider=provider),
    )


def _refused_by(told: dict[str, Any], check: str) -> None:
    """A check of ours refused this company's prices twice, and the answer says what it found."""
    name = f"data.sanitizer.{check}"
    assert (told["why"], told["cause"]) == ("asked_names.prices_unusable", name)
    found = catalog_words()[f"asked_names.check.{check}"]
    assert f"kept: {found['en']}." in told["detail"]
    token = ANSWER_LANGUAGE.set("zh")
    try:
        said = worded(told["detail"])
    finally:
        ANSWER_LANGUAGE.reset(token)
    assert f"未保存\uff1a{found['zh-CN']}。" in str(said)


def _fetch(host: SimpleNamespace, *companies: str, caller: str = "HUMAN") -> dict[str, Any]:
    request = SimpleNamespace(operation="DATA_FETCH", companies=companies)
    return data_question.route(SimpleNamespace(request=request, operations=host, caller=caller))


@pytest.fixture(autouse=True)
def _time_enough(monkeypatch: pytest.MonkeyPatch) -> None:
    """A slow machine's own work is not what these cases are about."""
    monkeypatch.setattr(asked_names, "ANSWER_WITHIN", 600.0)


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


class Told(Source):
    """A source that says what each of its names is; of one it does not know, nothing."""

    KINDS: Mapping[str, str] = MappingProxyType(
        {"SPY": "ETF", "RKLB": "EQUITY", "VFIAX": "MUTUALFUND"}
    )

    def fetch_hydration(
        self, *, listing_id: str, provider_symbol: str, start: date, end: date
    ) -> HydrationEvidence:
        found = super().fetch_hydration(
            listing_id=listing_id, provider_symbol=provider_symbol, start=start, end=end
        )
        return replace(found, instrument_type=self.KINDS.get(provider_symbol))


@pytest.mark.proves("product_host.a_questions_companies_bring_their_prices")
def test_the_names_a_file_wrote_are_brought_once_each_as_a_fund_or_a_company(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A list's own name is not asked for; the others are once, and again only where the file goes
    to work on a later session. Whoever may only read is refused by name."""
    listed = _list_of(("KO",))
    _hydrated(MarketDataRepository(workspace), listed)
    monkeypatch.setattr(data_question, "workspace_manifest", lambda _market: listed)
    source, friday, monday = Told(), date(2026, 7, 31), date(2026, 8, 3)
    host = _host(workspace, source)
    host.goals.clock = lambda: NOW - timedelta(days=3)

    def bring(*names: str, caller: str = "HUMAN", **through: date) -> dict[str, object] | None:
        return data_question.bring_written(names, host, caller, **through)

    held = data_question.asked_names(workspace)
    assert bring("KO", "SPY", "RKLB", "WHO") is None
    assert held.kinds(("SPY", "RKLB", "WHO")) == {"SPY": FUND, "RKLB": COMPANY, "WHO": COMPANY}
    assert bring("KO", "SPY", "RKLB", "WHO") is None
    assert sorted(symbol for symbol, _ in source.asked) == ["RKLB", "SPY", "WHO"]

    source.asked.clear()
    assert bring("SPY", caller="SERVICE_AUTOMATION") is None, "it stands here, so none is sent for"
    refused = bring("SPY", "VTI", caller="SERVICE_AUTOMATION")
    assert refused is not None and refused["failure_code"] == "asked_names.session_reads_only"
    assert "VTI" in str(refused["command"]) and "SPY" not in str(refused["command"])
    assert not source.asked

    host.goals.clock = lambda: NOW
    assert held.held(("SPY",))["SPY"].last == friday
    assert bring("SPY") is None and not source.asked, "a judgement reads what stands"
    assert bring("SPY", through=monday) is None
    assert source.asked == [("SPY", friday + timedelta(days=1))]


@pytest.mark.proves("product_host.a_questions_companies_bring_their_prices")
@pytest.mark.parametrize(
    ("name", "code"),
    [
        pytest.param("VFIAX", "asked_names.neither_fund_nor_company", id="a mutual fund"),
        pytest.param("QQQ", "asked_names.source_busy", id="a busy source"),
        pytest.param("NOPE", "asked_names.no_prices", id="no prices"),
    ],
)
def test_a_name_a_file_wrote_that_cannot_be_brought_is_refused_by_name(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, name: str, code: str
) -> None:
    listed = _list_of(("KO",))
    MarketDataRepository(workspace).bootstrap(listed)
    monkeypatch.setattr(data_question, "workspace_manifest", lambda _market: listed)
    # In their order: one that a busy source is not asked for any more is refused as well.
    monkeypatch.setattr("alphalattice.foundation.market_data_ops.runtime.asked_names.AT_ONCE", 1)
    source = Told()
    source.busy.add("QQQ")

    refused = data_question.bring_written(("SPY", name), _host(workspace, source), "HUMAN")

    assert refused is not None and refused["failure_code"] == code
    assert str(refused["detail"]).startswith(f"{name}: ")


@pytest.mark.proves("product_host.a_questions_companies_bring_their_prices")
def test_a_days_update_brings_the_names_a_running_file_wrote(workspace: Path) -> None:
    """They come up to the update's own session, and a second run of it asks for none again. A
    busy source stops the update by name; a name it has no price of since does not."""
    source, running = Source(), ["VTI"]
    thursday, friday, monday = date(2026, 7, 30), date(2026, 7, 31), date(2026, 8, 3)
    owner = object.__new__(WorkspaceDataUpdateApplication)
    owner.session = cast(Any, SimpleNamespace(workspace=workspace))
    owner.clock = lambda: NOW
    owner._bring_names_apart(thursday, source)
    assert not source.asked, "nothing runs on such a name"

    owner.names_apart = lambda: tuple(running)
    for day in (thursday, thursday, friday, friday):
        owner._bring_names_apart(day, source)
    asked = [start for _, start in source.asked]
    held = data_question.asked_names(workspace).held(running)["VTI"]
    assert len(asked) == 2 and asked[1] == held.last == friday

    source.halted.add("VTI")
    owner._bring_names_apart(monday, source)
    source.busy.add("QQQ")
    running.append("QQQ")
    with pytest.raises(ValueError, match=r"^workspace_data_update.held_valuation_unavailable$"):
        owner._bring_names_apart(monday, source)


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
    _refused_by(wrong, "quote_unit")
    assert absent["why"] == "asked_names.no_such_company"
    price = history.read_sql(
        statement="SELECT symbol, day, close FROM price WHERE symbol = 'VOD.L'"
    )
    assert price is not None and price["rows"] == [["VOD.L", "2026-08-06", 101.0]]


@pytest.mark.proves("product_host.an_asked_share_keeps_its_market_day_and_quote_unit")
def test_asked_quotes_follow_their_day_and_keep_their_source_basis(workspace: Path) -> None:
    """These prices are invented. The Yahoo instrument types and quote zones match the chart."""
    august = ("2026-08-05", "2026-08-06", "2026-08-07")
    fixtures = {
        "BTC-USD": ("USD", "CRYPTOCURRENCY", "UTC", ("2026-08-08", "2026-08-09", "2026-08-10")),
        "ETH-USD": ("USD", "CRYPTOCURRENCY", "UTC", ("2026-08-09",)),
        "EURUSD=X": (
            "USD",
            "CURRENCY",
            "Europe/London",
            ("2026-08-06", "2026-08-07", "2026-08-10"),
        ),
        "HKD=X": ("HKD", "CURRENCY", "Europe/London", august),
        "ES=F": ("USD", "FUTURE", "America/New_York", august),
        "CL=F": ("USD", "FUTURE", "America/New_York", august),
        "600519.SS": ("CNY", "EQUITY", "Asia/Shanghai", august),
        "000001.SZ": ("CNY", "EQUITY", "Asia/Shanghai", august),
        "000002.SZ": ("CNY", "EQUITY", "Asia/Shanghai", ("2026-08-06",)),
        "FAKE-USD": ("USD", "EQUITY", "UTC", ("2026-08-09",)),
    }

    class ChartSource(Source):
        def fetch_hydration(
            self, *, listing_id: str, provider_symbol: str, start: date, end: date
        ) -> HydrationEvidence:
            if provider_symbol == "SPY":
                return super().fetch_hydration(
                    listing_id=listing_id, provider_symbol=provider_symbol, start=start, end=end
                )
            self.asked.append((provider_symbol, end))
            unit, kind, zone, days = fixtures[provider_symbol]
            mainland = zone == "Asia/Shanghai"
            split_day = date(2026, 8, 7)
            return HydrationEvidence(
                daily_rows=tuple(
                    {
                        "session_date": day,
                        "open": 3.0,
                        "high": 4.0,
                        "low": 2.0,
                        "close": 3.5,
                        "volume": 0 if mainland and day == "2026-08-06" else 120,
                        "split_ratio": 2.0 if mainland and day == split_day.isoformat() else 0.0,
                        "cash_dividend": 0.0,
                        "capital_gain": 0.0,
                    }
                    for day in days
                ),
                actions=(
                    (CorporateActionEvent(listing_id, self.name, split_day, "SPLIT", 2.0, None),)
                    if mainland
                    else ()
                ),
                adjusted_closes=tuple(
                    ProviderAdjustedClosePoint(listing_id, self.name, date.fromisoformat(day), 3.5)
                    for day in days
                ),
                quote_unit=unit,
                instrument_type=kind,
                quote_zone=zone,
            )

    host = _host(workspace, ChartSource())
    # Friday's London date ends at 23:00 UTC in August. Sunday's coin date ends at midnight UTC.
    host.goals.clock = lambda: datetime(2026, 8, 10, 8, tzinfo=UTC)
    host.execute = lambda request, caller: data_question.route(
        WorkspaceOperationCall(host, request, caller)
    )
    answer = _fetch(host, *fixtures)
    ANSWERS["DATA_FETCH"].model_validate(answer)
    btc, eth, eur, hkd, es, cl, shanghai, shenzhen, idle, fake = answer["companies"]
    assert (btc["market"], btc["last_day"], btc["ended_at"], btc["price_basis"]) == (
        "COIN",
        "2026-08-09",
        "2026-08-10T00:00:00+00:00",
        "as_traded",
    )
    assert eth["last_day"] == btc["last_day"]
    assert (eur["market"], eur["last_day"], eur["ended_at"], eur["currency"], hkd["currency"]) == (
        "FX",
        "2026-08-07",
        "2026-08-07T23:00:00+00:00",
        "USD",
        "HKD",
    )
    assert eur["price_basis"] == hkd["price_basis"] == "indicative"
    assert (es["market"], es["last_day"], es["ended_at"], es["price_basis"]) == (
        "FUTURES",
        "2026-08-07",
        "2026-08-08T04:00:00+00:00",
        "vendor_chain",
    )
    assert cl["ended_at"] == es["ended_at"]
    assert (shanghai["market"], shenzhen["market"]) == ("XSHG", "XSHE")
    for share in (shanghai, shenzhen):
        assert (share["currency"], share["days_without_a_price"], share["price_basis"]) == (
            "CNY",
            1,
            "split_adjusted",
        )
    _refused_by(idle, "zero_volume")  # the source gave its day, so it has the symbol
    assert fake["why"] == "asked_names.no_such_company"
    assert "market" not in fake
    assert (data_question._symbol("BRK-B"), data_question._symbol("BF-B")) == ("BRK.B", "BF.B")

    look = PortfolioResearchOperationRequest(operation="ANALYZE_LOOK", names=("ES=F",))
    looked = tool_calls.route(WorkspaceOperationCall(host, look, "HUMAN"))
    (subject,) = looked["subjects"]
    assert subject["market_quote"]["ended_at"] == es["ended_at"]
    assert "ended its day at" in looked["sentence"]
    assert looked["sentence"].count("vendor chain spanning several contracts") == 1
    compare = PortfolioResearchOperationRequest(operation="ANALYZE_COMPARE", names=("ES=F", "CL=F"))
    refused = tool_calls.route(WorkspaceOperationCall(host, compare, "HUMAN"))
    assert (refused["failure_code"], refused["market"], refused["step"]) == (
        "analysis.market_comparison_unavailable",
        "FUTURES",
        "compare",
    )
    price = history.read_sql(
        statement="SELECT symbol, day, close, currency, price_basis, total_return FROM price"
        " WHERE symbol IN ('600519.SS', 'HKD=X') ORDER BY symbol, day"
    )
    assert price is not None and price["rows"] == [
        ["600519.SS", "2026-08-05", 3.5, "CNY", "split_adjusted", None],
        ["600519.SS", "2026-08-07", 3.5, "CNY", "split_adjusted", 0.0],
        ["HKD=X", "2026-08-05", 3.5, "HKD", "indicative", None],
        ["HKD=X", "2026-08-06", 3.5, "HKD", "indicative", None],
        ["HKD=X", "2026-08-07", 3.5, "HKD", "indicative", None],
    ]


ALL_DAYS = (date.min, date.max)
RECORDED = {
    # Rows that Yahoo gave on 2026-12-30: open, high, low, close, volume.
    "0700.HK": ("HKD", "EQUITY", "Asia/Hong_Kong", "2017-08-23", (298.6814880371094,) * 4 + (0,)),
    "VOD.L": (
        "GBp",
        "EQUITY",
        "Europe/London",
        "2024-05-01",
        (69.31999969482422, 67.5199966430664, 67.5, 67.4800033569336, 5_709_970),
    ),
    "CL=F": (
        "USD",
        "FUTURE",
        "America/New_York",
        "2020-04-20",
        (17.729999542236328, 17.850000381469727, -40.31999969482422, -37.630001068115234, 247947),
    ),
    "EURUSD=X": (
        "USD",
        "CURRENCY",
        "Europe/London",
        "2017-02-02",
        (1.076843500137329, 1.0826611518859863, 1.076843500137329, 1.0767391920089722, 0),
    ),
}


class Recorded(Source):
    """Half a year of plain days, with a row that Yahoo gave of one of them."""

    faulty = 1
    """On how many days, one after another, that row stands."""
    later: date | None = None
    """The one day of a further ask that the row stands on."""
    both = False
    """Whether the share splits and pays on that day, as its adjusted closes tell."""
    paid_on: date | None = None
    """The day of a plain payment, for which the whole history is read again."""
    gone = False
    """Whether the source gives no row of that day any more."""

    def fetch_hydration(
        self, *, listing_id: str, provider_symbol: str, start: date, end: date
    ) -> HydrationEvidence:
        unit, kind, zone, at, given = RECORDED[provider_symbol]
        of, day = asked_market(provider_symbol), date.fromisoformat(at)
        assert of is not None
        days = market_days.sessions(of, day - timedelta(days=120), day + timedelta(days=60))
        plainly = {one for one in days.tolist() if start <= one <= end}
        near = sorted({day, *plainly} if start <= day else plainly)
        wrong = [one for one in near if one >= day][: self.faulty] if not self.both else []
        wrong = [self.later] if self.later is not None else wrong
        near = [one for one in near if one != day or not self.gone]
        ex, close = self.paid_on or day, given[3] if given[3] > 0 else given[0]
        plain = (close, close, close, close, 100)
        paid = 0.5 if self.both or (self.paid_on in near) else 0.0
        events = [("SPLIT", 5.0, None)] if self.both else []
        events += [("CASH_DIVIDEND", None, paid)] if paid else []
        return HydrationEvidence(
            daily_rows=tuple(
                dict(
                    zip(
                        ("open", "high", "low", "close", "volume"),
                        given if one in wrong else plain,
                        strict=True,
                    ),
                    session_date=one.isoformat(),
                    split_ratio=5.0 if self.both and one == day else 0.0,
                    cash_dividend=paid if one == ex else 0.0,
                    capital_gain=0.0,
                )
                for one in near
            ),
            actions=tuple(
                CorporateActionEvent(
                    listing_id, self.name, ex, kind, ratio, cash, provenance=naming(self.again)
                )
                for kind, ratio, cash in events
            ),
            adjusted_closes=tuple(
                ProviderAdjustedClosePoint(
                    listing_id,
                    self.name,
                    one,
                    close if one >= ex else close - self.taken,
                )
                for one in near
            ),
            quote_unit=unit,
            instrument_type=kind,
            quote_zone=zone,
        )

    taken = 0.0
    """What its adjusted closes take off for the payment."""
    again: Repeat | None = None
    """The payment told once more, which was left out."""


@pytest.mark.proves("product_host.an_asked_share_keeps_its_market_day_and_quote_unit")
@pytest.mark.parametrize(
    ("sql", "said"),
    [
        (
            "SELECT max(close) / min(close) - 1 AS rose FROM price",
            True,
        ),
        ("SELECT day, close, dividend FROM price", False),
        ("SELECT exp(sum(ln(1 + total_return))) AS grew FROM price", False),
        ("SELECT symbol FROM company", False),
        ("SELECT close FROM price WHERE symbol = 'EURUSD=X'", False),
        ("SELECT close FROM price WHERE symbol IN ('EURUSD=X', 'VOD.L')", True),
    ],
)
def test_what_is_made_of_closes_says_that_it_holds_no_dividend(sql: str, said: bool) -> None:
    """Prices are adjusted for splits alone; read as a whole return they leave the dividends out."""
    assert data_question._reads_closes_alone(sql) is said


def _asked_on(workspace: Path, symbol: str, source: Recorded) -> tuple[SimpleNamespace, Any]:
    """A host whose clock stands thirty days after the recorded day, and what a fetch tells."""
    host = _host(workspace, source)
    day = date.fromisoformat(RECORDED[symbol][3])
    host.goals.clock = lambda: (
        datetime(day.year, day.month, day.day, 23, tzinfo=UTC) + timedelta(days=30)
    )
    host.execute = lambda request, caller: data_question.route(
        WorkspaceOperationCall(host, request, caller)
    )
    answer = _fetch(host, symbol)
    ANSWERS["DATA_FETCH"].model_validate(answer)
    return host, answer["companies"][0]


@pytest.mark.proves("product_host.an_asked_share_keeps_its_market_day_and_quote_unit")
@pytest.mark.parametrize(
    ("symbol", "stands", "said"),
    [
        ("0700.HK", False, None),
        ("VOD.L", False, "asked_names.check.invalid_ohlc"),
        ("CL=F", False, "asked_names.check.below_nought"),
        ("EURUSD=X", True, "asked_names.range_widened"),
    ],
    ids=["a closed day", "an open over its high", "below nought", "a rate past its range"],
)
def test_one_day_that_is_no_price_refuses_no_name(
    workspace: Path, symbol: str, stands: bool, said: str | None
) -> None:
    """The day is left out and named, now and when the name is asked about again; a rate's day
    stands, its range widened. Nothing is said of a day on which the exchange was closed."""
    host, told = _asked_on(workspace, symbol, Recorded())
    day = RECORDED[symbol][3]
    assert "why" not in told and told["days_with_a_price"] > 90, told
    sql = f"SELECT day, low, close FROM price WHERE symbol = '{symbol}' AND day = '{day}'"
    read = PortfolioResearchOperationRequest(operation="DATA_ASK", sql=sql)
    answer = host.execute(read, "HUMAN")
    assert [row[0] for row in answer["rows"]] == ([day] if stands else [])
    assert all(low <= close for _, low, close in answer["rows"])
    notes = [one for one in answer["notes"] if one.startswith(symbol)]
    assert notes == told.get("as_read", [])
    if said is None:
        assert not notes
    elif said.startswith("asked_names.check."):
        why = worded(said)
        assert notes == [f"{symbol}: left out, since {why}: {day}."]
        look = PortfolioResearchOperationRequest(operation="ANALYZE_LOOK", names=(symbol,))
        looked = tool_calls.route(WorkspaceOperationCall(host, look, "HUMAN"))
        assert looked["deceives"][-1] == notes[0]
    else:
        assert " on 1 of the " in notes[0]


@pytest.mark.proves("product_host.an_asked_share_keeps_its_market_day_and_quote_unit")
@pytest.mark.parametrize("symbol", ["0700.HK", "VOD.L"])
def test_a_half_days_close_from_before_the_auction_is_told_of_where_it_is_read(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, symbol: str
) -> None:
    """In Hong Kong, whose source was found so, and by the days a question can reach; not in
    London, which closes early on the same two eves."""
    plain = (400.0, 400.0, 400.0, 400.0, 100)
    monkeypatch.setitem(RECORDED, symbol, (*RECORDED[symbol][:3], "2024-12-31", plain))
    host, told = _asked_on(workspace, symbol, Recorded())

    def days(said: Any) -> list[str]:
        return [one.split("first: ")[1] for one in said if "closing auction" in one]

    def asked(statement: str) -> list[str]:
        sql = f"SELECT {statement} AND symbol = '{symbol}'"
        read = PortfolioResearchOperationRequest(operation="DATA_ASK", sql=sql)
        return days(host.execute(read, "HUMAN")["notes"])

    def look(until: str | None = None) -> list[str]:
        named = {"names": (symbol,), "until": until}
        request = PortfolioResearchOperationRequest(operation="ANALYZE_LOOK", **named)
        with tracking_price_reads():
            answer = tool_calls.route(WorkspaceOperationCall(host, request, "HUMAN"))
        return days(answer["deceives"])

    def table(first: str) -> list[str]:
        sessions = np.arange(first, "2025-01-31", dtype="datetime64[D]")
        rows = TableRows({}, sessions, {"from": "", "do": []}, None)
        source = f"SELECT symbol, day, close FROM price WHERE symbol = '{symbol}'"
        early = partial(data_question.half_day_closes, host)
        return days(tool_calls._rowed(lambda _: rows, lambda _: {}, early, source).notes)

    eve = "close FROM price WHERE day = '2024-12-31'"
    found = [
        *(days(told.get("as_read", [])), asked(f"day, {eve}"), asked(f"high AS day, {eve}")),
        *(look(), look(until="2024-12-31"), table("2024-12-27")),
    ]
    every, one = ["2025-01-28, 2024-12-31, 2024-12-24."], ["2024-12-31."]
    here = [every, one, one, ["2025-01-28."], ["2024-12-31, 2024-12-24."]]
    here.append(["2025-01-28, 2024-12-31."])
    assert found == (here if symbol == "0700.HK" else [[]] * 6)
    assert not asked("day, close FROM price WHERE day IN ('2024-12-27', '2024-12-30')")
    assert not asked("day, volume FROM price WHERE day = '2024-12-31'"), "no close is read"


@pytest.mark.proves("product_host.an_asked_share_keeps_its_market_day_and_quote_unit")
def test_a_name_with_many_such_days_is_refused_with_what_was_found(workspace: Path) -> None:
    """Of about a hundred days two are more than one in a hundred."""
    source = Recorded()
    source.faulty = 2
    _, told = _asked_on(workspace, "VOD.L", source)
    _refused_by(told, "invalid_ohlc")
    assert "days_with_a_price" not in told


@pytest.mark.proves("product_host.an_asked_share_keeps_its_market_day_and_quote_unit")
@pytest.mark.parametrize("read", ["its last days", "whole without it", "whole and mended"])
def test_a_day_left_out_counts_until_a_price_of_it_stands(workspace: Path, read: str) -> None:
    """One of a hundred days passes; one more in a later ask is two, and what stood stands. The
    store takes no day in among those it has, so one its source mends stays out, and is named."""
    source = Recorded()
    host, told = _asked_on(workspace, "VOD.L", source)
    assert "why" not in told
    source.later = date(2024, 6, 3)
    if read == "whole and mended":
        source.later, source.faulty = None, 0
    if read != "its last days":
        source.paid_on, source.taken = date(2024, 6, 4), 0.5
        source.gone = read == "whole without it"
    now = host.goals.clock()
    host.goals.clock = lambda: now + timedelta(days=5)
    (again,) = _fetch(host, "VOD.L")["companies"]
    if read == "whole and mended":
        assert "why" not in again and again["last_day"] > told["last_day"], again
        assert again["as_read"] == told["as_read"]
        return
    _refused_by(again, "invalid_ohlc")
    assert (again["last_day"], again["as_read"]) == (told["last_day"], told["as_read"])


@pytest.mark.proves("product_host.an_asked_share_keeps_its_market_day_and_quote_unit")
def test_an_answer_names_a_payment_left_out_in_its_days_and_once_those_added(
    workspace: Path,
) -> None:
    """A name kept without a payment gets it with its next days. The one its source lists again is
    named by every answer over that day that reads payments, and by no other."""
    source = Recorded()
    host, _ = _asked_on(workspace, "VOD.L", source)
    kept_for = history.kept_file_workspace(workspace)
    assert kept_for is not None
    history.remove_workspace_file(kept_for, "asked-names/payouts/VOD.L.json")
    source.paid_on, source.taken = date(2024, 4, 4), 0.5
    source.again = Repeat(date(2024, 4, 12), 0.5)
    now = host.goals.clock()
    host.goals.clock = lambda: now + timedelta(days=5)
    (told,) = _fetch(host, "VOD.L")["companies"]
    added, left_out = [one for one in told["as_read"] if "2024-04" in one]
    assert "2024-04-04" in added
    assert "2024-04-12" in left_out and "0.5" in left_out

    def notes(column: str, first: str) -> list[str]:
        sql = f"SELECT day, {column} FROM price WHERE symbol = 'VOD.L' AND day >= '{first}'"
        asked = PortfolioResearchOperationRequest(operation="DATA_ASK", sql=sql)
        return [one for one in host.execute(asked, "HUMAN")["notes"] if "2024-04" in one]

    assert notes("total_return", "2024-04-01") == [left_out]
    assert notes("total_return", "2024-04-15") == notes("close", "2024-04-01") == []


@pytest.mark.proves("product_host.an_asked_share_keeps_its_market_day_and_quote_unit")
def test_the_answer_that_brings_a_payment_in_says_so_where_it_gives_the_return(
    workspace: Path,
) -> None:
    """The fetch is the question's own, and nobody reads that answer. One over other days, or of
    closes alone, says nothing and leaves it to the one it changes."""
    source = Recorded()
    host, before = _asked_on(workspace, "VOD.L", source)
    kept_for = history.kept_file_workspace(workspace)
    assert kept_for is not None
    history.remove_workspace_file(kept_for, "asked-names/payouts/VOD.L.json")
    source.paid_on, source.taken = date(2024, 4, 4), 0.5
    now = host.goals.clock()
    host.goals.clock = lambda: now + timedelta(days=5)

    def notes(column: str, first: str) -> list[str]:
        sql = f"SELECT day, {column} FROM price WHERE symbol = 'VOD.L' AND day >= '{first}'"
        asked = PortfolioResearchOperationRequest(operation="DATA_ASK", sql=sql)
        return [one for one in host.execute(asked, "HUMAN")["notes"] if "2024-04-04" in one]

    assert notes("close", "2024-04-01") == notes("total_return", "2024-04-15") == []
    held = data_question.asked_names(workspace).held(["VOD.L"])["VOD.L"].last
    assert held is not None and str(held) > before["last_day"]  # the first question read it
    assert [len(notes("total_return", "2024-04-01")) for _ in range(2)] == [1, 0]


@pytest.mark.proves("product_host.an_asked_share_keeps_its_market_day_and_quote_unit")
@pytest.mark.parametrize("agrees", [True, False])
def test_a_payment_on_the_day_of_a_split_stands_where_the_source_proves_it(
    workspace: Path, agrees: bool
) -> None:
    """The source's own adjusted close of that day tells that it is per new share."""
    source = Recorded()
    source.both, source.taken = True, 0.5 if agrees else 0.1
    host, told = _asked_on(workspace, "VOD.L", source)
    if not agrees:
        _refused_by(told, "ambiguous_same_day_actions")
        assert not data_question.as_read(host, ["VOD.L"], paid=ALL_DAYS), (
            "nothing proved, none said"
        )
        return
    (note,) = told["as_read"]
    assert "2024-05-01" in note and "per new share" in note
    sql = "SELECT total_return FROM price WHERE symbol = 'VOD.L' AND day = '2024-05-01'"
    read = PortfolioResearchOperationRequest(operation="DATA_ASK", sql=sql)
    answer = host.execute(read, "HUMAN")
    ((came,),) = answer["rows"]
    close = RECORDED["VOD.L"][4][3]
    assert came == pytest.approx(0.5 / close) and note in answer["notes"]


@pytest.mark.proves("data_layer.a_guessed_view_is_read_and_said")
def test_a_guessed_view_is_asked_about_only_after_its_refusal(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The columns keep the names they were given, and the answer says what was read. A statement
    whose views stand is never searched for a guess, whatever its other names look like, and one
    with a table of its own by the view's name is refused as it was written."""
    host, _ = _asked_on(workspace, "VOD.L", Recorded())
    guessed: list[str] = []
    meant = data_question.as_meant
    monkeypatch.setattr(data_question, "as_meant", lambda one: (guessed.append(one), meant(one))[1])

    def asked(view: str) -> dict[str, Any]:
        rows = f"FROM {view} WHERE symbol = 'VOD.L' ORDER BY day LIMIT 2"
        return sent(f"SELECT close AS prices {rows}")

    def sent(sql: str) -> dict[str, Any]:
        read = PortfolioResearchOperationRequest(operation="DATA_ASK", sql=sql)
        return cast(dict[str, Any], host.execute(read, "HUMAN"))

    plain = asked("price")
    assert not guessed and plain["columns"] == ["prices"]
    told = asked("prices")
    assert len(guessed) == 1 and (told["columns"], told["rows"]) == (["prices"], plain["rows"])
    assert told["notes"][0].startswith("`prices` was read as `price`.")
    assert asked("no_view")["failure_code"] == "experience.sql_off_the_surface"
    own = sent("WITH price AS (SELECT 1 AS close) SELECT close FROM prices")
    assert own["failure_code"] == "experience.sql_off_the_surface"
    # Where the parser's place does not hold the name nothing changes, and it is asked but once.
    guessed.clear()
    monkeypatch.setattr(sql_read.sql_slips, "respelled", lambda statement, _: statement)
    assert asked("prices")["failure_code"] == "experience.sql_off_the_surface"
    assert len(guessed) == 1


@pytest.mark.proves("product_host.an_asked_share_keeps_its_market_day_and_quote_unit")
def test_a_chinese_share_over_the_new_year_leaves_every_later_name_answered(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An American name asked after it is answered, also in a place an earlier release stopped at
    the end of Shanghai's record, and the first session of January comes in."""

    class YearsEnd(Source):
        def fetch_hydration(
            self, *, listing_id: str, provider_symbol: str, start: date, end: date
        ) -> HydrationEvidence:
            asked = super().fetch_hydration(
                listing_id=listing_id,
                provider_symbol=provider_symbol,
                start=date(2026, 7, 1),
                end=date(2026, 7, 2),
            )
            days = ("2026-12-30", "2026-12-31", "2027-01-04")
            told = {day for day in days if start.isoformat() <= day <= end.isoformat()}
            (row, *_), (point, *_) = asked.daily_rows, asked.adjusted_closes
            return replace(
                asked,
                daily_rows=tuple({**row, "session_date": day} for day in sorted(told)),
                adjusted_closes=tuple(
                    replace(point, session_date=date.fromisoformat(day)) for day in sorted(told)
                ),
                quote_unit="CNY" if provider_symbol == "000001.SZ" else "USD",
            )

    host = _host(workspace, YearsEnd())
    host.goals.clock = lambda: datetime(2026, 12, 31, 1, tzinfo=UTC)
    with monkeypatch.context() as earlier:
        ended = Mock(side_effect=ValueError("The XSHG holidays are only recorded to the year 2026"))
        earlier.setattr(calendar, "recorded_schedule", ended)
        with pytest.raises(ValueError, match="only recorded to the year 2026"):
            _fetch(host, "000001.SZ")
    lasts = []
    for now, names in (
        (datetime(2026, 12, 31, 1, tzinfo=UTC), ("AAPL", "000001.SZ")),
        (datetime(2027, 1, 5, 1, tzinfo=UTC), ("000001.SZ", "KO")),
    ):
        host.goals.clock = lambda now=now: now
        for name in names:
            (told,) = _fetch(host, name)["companies"]
            lasts.append((name, told.get("last_day"), told.get("why")))
    assert lasts == [
        ("AAPL", "2026-12-30", None),
        ("000001.SZ", "2026-12-30", None),
        ("000001.SZ", "2027-01-04", None),
        ("KO", "2027-01-04", None),
    ]


@pytest.mark.proves("product_host.comparison_pairs_shares_on_utc_closes")
@pytest.mark.parametrize(
    ("names", "cutoff", "linked"),
    [
        (("7203.T", "GOOGL"), "2026-08-07T06:30:00+00:00", False),
        (("0700.HK", "TCEHY"), "2026-08-07T08:00:00+00:00", True),
    ],
    ids=["tokyo-and-new-york", "tencent-share-and-receipt"],
)
def test_compare_uses_the_other_markets_last_close_and_an_exact_rate_day(
    workspace: Path, names: tuple[str, str], cutoff: str, linked: bool
) -> None:
    """The Friday Asian cutoff pairs with Wednesday's U.S. close after a missing Thursday."""

    class OverseasSource(Source):
        def fetch_hydration(
            self, *, listing_id: str, provider_symbol: str, start: date, end: date
        ) -> HydrationEvidence:
            currency, instrument, zone, first, last = {
                "7203.T": ("JPY", "EQUITY", "Asia/Tokyo", 5, 7),
                "GOOGL": ("USD", "EQUITY", "America/New_York", 4, 5),
                "JPY=X": ("JPY", "CURRENCY", "Europe/London", 4, 5),
                "0700.HK": ("HKD", "EQUITY", "Asia/Hong_Kong", 5, 7),
                "TCEHY": ("USD", "EQUITY", "America/New_York", 4, 5),
                "HKD=X": ("HKD", "CURRENCY", "Europe/London", 4, 6),
            }[provider_symbol]
            days = tuple(date(2026, 8, day) for day in range(first, last + 1))
            closes = [100.0 + index for index in range(len(days))]
            return HydrationEvidence(
                daily_rows=tuple(
                    {
                        "session_date": day.isoformat(),
                        "open": close,
                        "high": close,
                        "low": close,
                        "close": close,
                        "volume": 100,
                        "split_ratio": 0.0,
                        "cash_dividend": 0.0,
                        "capital_gain": 0.0,
                    }
                    for day, close in zip(days, closes, strict=True)
                ),
                actions=(),
                adjusted_closes=tuple(
                    ProviderAdjustedClosePoint(listing_id, self.name, day, close)
                    for day, close in zip(days, closes, strict=True)
                ),
                quote_unit=currency,
                instrument_type=instrument,
                quote_zone=zone,
            )

    host = _host(workspace, OverseasSource())
    host.goals.clock = lambda: datetime(2026, 8, 8, 18, tzinfo=UTC)
    host.execute = lambda request, caller: data_question.route(
        WorkspaceOperationCall(host, request, caller)
    )
    request = PortfolioResearchOperationRequest(operation="ANALYZE_COMPARE", names=names)
    answer = tool_calls.route(WorkspaceOperationCall(host, request, "HUMAN"))
    assert answer["status"] == "ANALYZE_COMPARE", answer
    asian, new_york = answer["subjects"]
    assert asian["pairs"] == new_york["pairs"] == 3
    assert asian["cutoff"] == cutoff
    assert new_york["closed_at"] == "2026-08-05T20:00:00+00:00"
    assert asian["native_return"] == pytest.approx(0.02)
    assert asian["rate_checks"][-1]["day"] == "2026-08-06"
    if linked:
        assert asian["issuer_id"] == new_york["issuer_id"]
        assert asian["issuer_id"]
        assert asian["usd_return"] == pytest.approx(0.0)
    else:
        assert asian["issuer_id"] is None and new_york["issuer_id"] is None
        assert asian["usd_return"] is None
        assert asian["rate_checks"][-1]["yahoo_usd_per_unit"] is None
    assert new_york["usd_return"] == new_york["native_return"]


def _until(goal: str, hours: int) -> Callable[..., None]:
    def opened(workspace: Path, _host: Any, _patch: pytest.MonkeyPatch) -> None:
        until = NOW + timedelta(hours=hours)
        set_network_access(workspace, enabled=True, now=NOW, delegation=goal, until=until)

    return opened


def _set(enabled: bool) -> Callable[..., None]:
    return lambda workspace, *_: set_network_access(workspace, enabled=enabled, now=NOW) and None


def _said(*answers: tuple[str, str]) -> Callable[..., None]:
    return lambda _workspace, host, _patch: host.goals.store.decisions.extend(answers)


def _both(*arranged: Callable[..., None]) -> Callable[..., None]:
    def all_of(*given: Any) -> None:
        for one in arranged:
            one(*given)

    return all_of


def _unread(workspace: Path, _host: Any, _patch: pytest.MonkeyPatch) -> None:
    (workspace / CONTROL_PATH).parent.mkdir(parents=True, exist_ok=True)
    (workspace / CONTROL_PATH).write_text("{", encoding="utf-8")


_OFF = "asked_names.network_not_allowed"
_ASKED = "network.asked_prices"
_ALLOWED: dict[str, tuple[Callable[..., None], str]] = {
    "never-set": (lambda *_: None, "ASKED"),
    "the-persons-on": (_set(enabled=True), "PERSON"),
    "the-persons-off": (_set(enabled=False), _OFF),
    "an-earlier-no-to-prices": (_said((_ASKED, "decline")), _OFF),
    "an-earlier-no-to-the-network": (_said(("network.workspace_access", "decline")), _OFF),
    "a-no-to-daily-updates": (_said(("network.daily_updates", "decline")), "ASKED"),
    "a-yes-after-the-no": (_said((_ASKED, "approve"), (_ASKED, "decline")), "ASKED"),
    "a-first-use-open": (_until("goal:one", 24), "FIRST_USE_DELEGATION"),
    "a-trial-open": (_until("tryout-goal:one", 24), "TRYOUT_DELEGATION"),
    "a-first-use-ended": (_until("goal:one", -1), "ASKED"),
    "a-no-with-a-first-use-open": (
        _both(_until("goal:one", 24), _said((_ASKED, "decline"))),
        _OFF,
    ),
    "a-no-with-a-trial-open": (
        _both(_until("tryout-goal:one", 24), _said(("network.workspace_access", "decline"))),
        _OFF,
    ),
    "a-no-to-daily-updates-with-a-first-use-open": (
        _both(_until("goal:one", 24), _said(("network.daily_updates", "decline"))),
        "FIRST_USE_DELEGATION",
    ),
    "a-control-that-does-not-read": (_unread, _OFF),
    "the-operators-switch": (
        lambda _w, _h, patch: patch.setenv("ALPHALATTICE_NETWORK_DISABLED", "1"),
        _OFF,
    ),
    "a-source-that-is-asked-for": (
        lambda _w, host, patch: patch.setattr(host.data_update, "provider", Asked()),
        _OFF,
    ),
    "a-scripts-own-call": (
        lambda _w, _h, patch: patch.setattr(data_question.runs, "asks", lambda: True),
        _OFF,
    ),
}
"""What stands in the workspace when a company is asked about, and whose yes its prices are read
under, or that none are."""


@pytest.mark.proves("composition.a_question_asked_is_the_yes_to_its_public_data")
@pytest.mark.parametrize("case", _ALLOWED, ids=str)
def test_a_question_that_names_a_company_is_the_yes_to_its_prices(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """For that call alone: nothing is written of it, and the person's own off, their earlier no
    and whatever does not read stand above it."""
    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    monkeypatch.setattr(data_question, "bring_reports", lambda *_a, **_k: {})
    host, (arrange, wanted) = _host(workspace, source := Shipped()), _ALLOWED[case]
    arrange(workspace, host, monkeypatch)
    control = workspace / CONTROL_PATH
    before = control.read_bytes() if control.is_file() else None
    answer = _fetch(host, "RKLB")
    assert (control.read_bytes() if control.is_file() else None) == before
    if wanted == _OFF:
        assert (answer["failure_code"], source.asked) == (_OFF, [])
        assert "network_use" not in answer
        return
    ANSWERS["DATA_FETCH"].model_validate(answer)
    assert answer["network_use"]["under"] == wanted
    assert answer["network_use"]["words"] == (
        "The daily prices of RKLB were read from Yahoo just now."
    )
    assert "network_use" not in _fetch(host, "RKLB") and len(source.asked) == 1


@pytest.mark.proves("composition.a_question_asked_is_the_yes_to_its_public_data")
def test_a_stop_holds_before_every_request_that_has_not_started(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The person turns the network off while one company's prices are on their way, the next
    waits its turn and another question waits for the store: the first ends, no other starts."""
    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    monkeypatch.setattr(data_question, "bring_reports", lambda *_a, **_k: {})
    monkeypatch.setattr(asked_names, "AT_ONCE", 1)
    host, turn = _host(workspace, source := Shipped()), _Turn()
    monkeypatch.setitem(asked_names._turns, data_question.asked_names(workspace).path, turn)
    source.hold = Event()
    with ThreadPoolExecutor(2) as people:
        first = people.submit(_fetch, host, "RKLB", "VTI")
        assert source.reached.wait(60)
        second = people.submit(_fetch, host, "QQQ")
        assert turn.second.wait(60)
        set_network_access(workspace, enabled=False, now=NOW)
        source.hold.set()
        told, waited = first.result(60), second.result(60)
    assert [symbol for symbol, _ in source.asked] == ["RKLB"]
    assert (told["failure_code"], waited["failure_code"]) == (_OFF, _OFF)
    assert told["command"] == "alphalattice data fetch VTI"
    assert "RKLB" in told["network_use"]["words"] and "VTI" not in told["network_use"]["words"]
    came, left = told["companies"]
    assert came["fetched_now"] and "why" not in came and left["why"] == _OFF
    assert "network_use" not in waited


@pytest.mark.proves("composition.a_question_asked_is_the_yes_to_its_public_data")
def test_a_question_sends_nothing_while_a_run_holds_offline_or_who_asks_may_only_read(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A study's hold and a member's sealed matter stand whatever is named; a name nobody knows is
    asked of the source and said to have nothing."""
    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    host = _host(workspace, source := Shipped())
    with held_offline():
        assert _fetch(host, "RKLB")["failure_code"] == _OFF
    sent = REQUEST_PROVENANCE.set(RequestProvenance(reads_only=True))
    try:
        stopped = _fetch(host, "RKLB", "Rocket Lab")
    finally:
        REQUEST_PROVENANCE.reset(sent)
    assert stopped["failure_code"] == "asked_names.session_reads_only"
    assert stopped["command"] == "alphalattice data fetch RKLB"
    assert not source.asked
    monkeypatch.setattr(data_question, "bring_reports", lambda *_a, **_k: {})
    nobody = _fetch(host, "NOPE")
    assert nobody["companies"][0]["why"] == "asked_names.no_prices"
    assert "network_use" not in nobody


@pytest.mark.proves("composition.a_question_asked_is_the_yes_to_its_public_data")
def test_a_name_a_file_wrote_is_no_question_and_its_refusal_names_the_one_that_brings_it(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Where the person set nothing, a file's names send for nothing; asked about by the command
    the refusal gives, they come, and the file is judged on them."""
    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    monkeypatch.setattr(data_question, "bring_reports", lambda *_a, **_k: {})
    listed = _list_of(("KO",))
    MarketDataRepository(workspace).bootstrap(listed)
    monkeypatch.setattr(data_question, "workspace_manifest", lambda _market: listed)
    host = _host(workspace, source := Shipped())
    refused = data_question.bring_written(("RKLB",), host, "HUMAN")
    assert refused is not None and refused["failure_code"] == _OFF
    assert (refused["command"], source.asked) == ("alphalattice data fetch RKLB", [])
    assert _fetch(host, "RKLB")["network_use"]["under"] == "ASKED"
    assert data_question.bring_written(("RKLB",), host, "HUMAN") is None
    assert len(source.asked) == 1


@pytest.mark.proves("product_host.a_questions_companies_bring_their_prices")
def test_a_persons_off_is_said_with_the_question_that_turns_it_on(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing is sent, the one question names the prices and no filing, and a name held already
    is told."""
    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    host = _host(workspace, None)
    set_network_access(workspace, enabled=False, now=NOW)
    stopped = worded_refusal(_fetch(host, "RKLB"), workspace=workspace, now=NOW)
    assert stopped["failure_code"] == _OFF
    assert stopped["detail"] == catalog_words()[_OFF]["en"]
    (question,) = stopped["person_questions"]
    assert question["code"] == _ASKED
    assert "Yahoo" in question["words"] and "no filing" in question["words"]
    assert not (workspace / "asked-names.duckdb").exists()
    _fetch(_host(workspace, Source()), "VTI")
    stopped = _fetch(host, "VTI", "RKLB", "Alphabet")
    held, owed, several = stopped["companies"]
    assert held["last_day"] == "2026-08-03" and "why" not in held
    assert owed["why"] == stopped["failure_code"] == _OFF
    assert several["why"] == "asked_names.several_fit"


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What is asked of the SEC, which answers for every company but RKLB."""
    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    sent: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request.url.path)
        if "1819994" in request.url.path:
            return httpx.Response(503)
        if request.url.path.endswith("company_tickers.json"):
            return httpx.Response(200, json=REGISTER)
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
    set_network_access(workspace, enabled=False, now=NOW)
    source = Source()  # it answers here, so the prices alone come
    host = _host(workspace, source)
    _fetch(host, "APP", "VTI", "NOPE")
    set_network_access(workspace, enabled=True, now=NOW)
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
def test_a_symbol_without_a_price_is_looked_up_with_the_sec_before_it_is_nobodys(
    workspace: Path, sent: list[str]
) -> None:
    """Where neither the workspace nor the source knows a symbol, the SEC's own file says whether a
    company goes by it: one does, and keeps the source's word on its prices; one does not."""
    source = Source()
    source.halted.add("APP")
    host = _host(workspace, source)
    host.review = None
    prices = PortfolioResearchOperationRequest(operation="DATA_FETCH", companies=("APP",))
    host.execute = lambda request, *, caller: _fetch(host, *request.companies, caller=caller)

    def unknown(name: str) -> NotHeld:
        return NotHeld("analysis.name_unknown", asked=name, nearest=["APP"])

    # A question of prices alone sends the SEC nothing, so it calls no symbol nobody's.
    before = data_question.bring(prices.companies, host, "HUMAN", unknown)["APP"]
    assert not sent and before.symbol == "APP"
    assert before.lack.why == "asked_names.no_prices" and before.lack.nearest == ("APP",)
    answer = _fetch(host, "APP", "NOPE")
    app, nobody = answer["companies"]
    assert [path for path in sent if path.endswith("company_tickers.json")] == sent[:1]
    assert (app["symbol"], app["name"], app["why"]) == (
        "APP",
        "AppLovin Corp",
        "asked_names.no_prices",
    )
    assert app["reports"]["read_now"] and app["reports"]["new_filings"] > 0
    assert (nobody["why"], nobody["reports"]["why"]) == (
        "asked_names.no_prices",
        company_reports.NOT_A_FILER,
    )
    assert history.read_sql(statement="SELECT count(*) FROM figure WHERE symbol = 'APP'")["rows"][
        0
    ][0]
    # The file stands for this Host now: its names are known, and who is in none of it is nobody.
    sent.clear()
    assert _fetch(host, "applovin")["companies"][0]["symbol"] == "APP" and not sent
    assert data_question.bring(("NOPE",), host, "HUMAN", unknown)["NOPE"].symbol is None


@pytest.mark.proves("composition.a_question_asked_is_the_yes_to_its_public_data")
def test_a_company_named_brings_its_reports_and_no_consent_is_kept(
    workspace: Path, sent: list[str]
) -> None:
    """They come with its prices and are not read again; one the SEC does not answer for keeps its
    prices and says so. After the person's stop, their no to an earlier question, a first use
    open or not, or over a consent that does not read, nothing is sent."""
    host = _host(workspace, Source())

    def fetched() -> tuple[dict[str, Any], list[dict[str, Any]]]:
        answer = _fetch(host, "APP", "RKLB", "VTI")
        return answer, [one["reports"] for one in answer["companies"]]

    answer, (app, rocket, fund) = fetched()
    assert app["read_now"] and app["new_figures"] > 0 and app["new_filings"] > 0
    assert (rocket["why"], fund["why"]) == (company_reports.NO_ANSWER, company_reports.NOT_A_FILER)
    assert answer["network_use"]["under"] == "ASKED"
    assert answer["network_use"]["words"].endswith("of APP were read from the SEC just now.")
    assert evidence_source_consent(workspace).actor == "DEFAULT"
    assert not admission.files_permitted(workspace, NOW)  # nothing behind the question may read
    quarter = "SELECT count(*) FROM figure WHERE symbol = 'APP' AND figure = 'revenue'"
    assert history.read_sql(statement=quarter)["rows"][0][0] > 0
    sent.clear()
    answer, (app, *_) = fetched()
    assert not app["read_now"] and "network_use" not in answer
    assert not any("1751008" in path for path in sent)
    for actor in (REVOKED, "UNREADABLE"):
        record_evidence_source_consent(workspace, replace(DEFAULT_SOURCE_CONSENT, actor=actor))
        sent.clear()
        assert fetched()[1][1]["why"] == company_reports.NOT_OPEN and not sent
    record_evidence_source_consent(workspace, replace(DEFAULT_SOURCE_CONSENT, actor="HUMAN"))
    _both(_until("goal:one", 24), _said((_ASKED, "decline")))(workspace, host, None)
    assert fetched()[1][1]["why"] == company_reports.NOT_OPEN and not sent


@pytest.mark.proves("composition.a_question_asked_is_the_yes_to_its_public_data")
def test_a_company_whose_prices_do_not_pass_has_its_reports_read(
    workspace: Path, sent: list[str]
) -> None:
    """What the SEC knows of it is found by its symbol, and its prices still say why they are not
    here."""
    source = Source()
    source.invalid_prices.add("APP")
    app, nobody = _fetch(_host(workspace, source), "APP", "NOPE")["companies"]
    _refused_by(app, "invalid_ohlc")
    assert app["reports"]["read_now"] and app["reports"]["new_figures"] > 0
    assert "reports" not in nobody
    found = "SELECT count(*) FROM figure WHERE symbol = 'APP' AND figure = 'revenue'"
    said = history.read_sql(statement=found)
    assert said["rows"][0][0] > 0 and not said["notes"]
    (why,) = history.read_sql(statement="SELECT day FROM price WHERE symbol = 'APP'")["notes"]
    assert why == "No price of APP stands here: `alphalattice data fetch APP` says why."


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
    assert "name one by its `symbol`" in str(told(host, asked))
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


_LATEST = {"count": 3, "latest": "2026-11-05"}
_REACH: dict[str, tuple[str, dict[str, Any], str | None]] = {
    "another-form": (
        "revenue",
        {"without_figures": _LATEST | {"form": "20-F"}},
        "APP: figures here are read from forms 10-Q and 10-K alone",
    ),
    "none-kept": (
        "revenue",
        {"without_figures": _LATEST | {"form": "10-K"}},
        "APP has no figure here, though it reports on a form that is read",
    ),
    "behind": (
        "revenue",
        {"newest_figure": "2026-02-20", "without_figures": _LATEST | {"form": "10-Q"}},
        "APP: its newest figure here is from its report of 2026-02-20",
    ),
    "split-unknown": (
        "earnings_per_share",
        {"first_of_shares": "2009-03-18"},
        "not moved by a split before that day",
    ),
    "no-share-asked": ("revenue", {"first_of_shares": "2009-03-18"}, None),
    "two-values": (
        "revenue",
        {},
        "APP, revenue, 2015-01-01 to 2015-12-31, has two values: 3,825,691,000 USD in the 10-K of"
        " 2016-02-22 (tag SalesRevenueNet), and 3,963,313,000 USD in the 10-K of 2018-02-28",
    ),
}


@pytest.mark.proves("product_host.a_question_on_reports_says_how_far_they_are_read")
@pytest.mark.parametrize("case", _REACH, ids=str)
def test_an_answer_says_what_a_companys_figures_cannot(
    workspace: Path, sent: list[str], monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """A company on a form that is not read, one whose newest reports have no figure yet, and a
    figure a share older than the first price; nothing where the figure asked is moved by none.
    The same once the network is off, since the figures held still answer."""
    figure, stands, wanted = _REACH[case]
    reach = dict.fromkeys(("newest_figure", "first_of_shares", "without_figures")) | stands
    monkeypatch.setattr(
        data_question, "standing", lambda port, listings: dict.fromkeys(listings, reach)
    )

    def twice(_: Any, listings: list[str], *__: Any) -> dict[str, Any]:
        one: dict[str, Any] = {"figure": "revenue", "start": "2015-01-01", "end": "2015-12-31"}
        each = {"form": "10-K", "tag": "SalesRevenueNet"}
        one["earlier"] = each | {"value": 3_825_691_000.0, "day": "2016-02-22"}
        one["later"] = each | {"value": 3_963_313_000.0, "day": "2018-02-28"}
        shown = [one | {"listing": listings[0]}] if case == "two-values" else []
        return {"companies": len(shown), "periods": len(shown), "shown": shown}

    monkeypatch.setattr(data_question, "told_twice", twice)
    host = _host(workspace, Source())
    host.reported_figures = SimpleNamespace(
        command=SimpleNamespace(task=lambda: None, companies=lambda: ())
    )
    host.execute = lambda request, caller: data_question.route(
        WorkspaceOperationCall(host, request, caller)
    )
    asked = f"SELECT value FROM figure WHERE symbol = 'APP' AND figure = '{figure}'"
    request = PortfolioResearchOperationRequest(operation="DATA_ASK", experience_statement=asked)

    def told() -> list[str]:
        notes = data_question.route(WorkspaceOperationCall(host, request, "HUMAN"))["notes"]
        ours = [said for *_, said in _REACH.values() if said is not None]
        return [said for said in ours if any(said in note for note in notes)]

    assert told() == ([] if wanted is None else [wanted])
    if case == "two-values":  # what a past day knew is told no later value
        at = " AND public_at < '2017-01-01'"
        for then, telling in ((" AND until IS NULL", [wanted]), (at, [])):
            request = replace(request, sql=asked + then, experience_statement=None)
            assert told() == telling, then
        request = replace(request, sql=asked, experience_statement=None)
    sent.clear()
    set_network_access(workspace, enabled=False, now=NOW)
    assert told() == ([] if wanted is None else [wanted]) and not sent


_ALL_DAYS = ["period_start", "period_end", "value"]
_NOUGHT: dict[str, tuple[str, object, bool]] = {
    "a-revenue-of-nought": ("figure = 'revenue'", 0.0, True),
    "of-a-past-day": ("figure = 'revenue' AND known_day <= DATE '2026-12-31'", "0.00", True),
    "a-share-that-earned-nought": ("figure = 'earnings_per_share'", 0.0, False),
    "above-nought": ("figure = 'revenue'", 1200.0, False),
}


@pytest.mark.proves("product_host.a_question_on_reports_says_how_far_they_are_read")
@pytest.mark.parametrize("case", _NOUGHT, ids=str)
def test_a_total_of_nought_is_never_confirmed(
    workspace: Path, sent: list[str], monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """In one sentence that names no company: whose a number is, a statement may leave open."""
    where, value, told = _NOUGHT[case]
    found = {"columns": ["value"], "types": [], "rows": [[value]], "truncated": False, "notes": []}
    monkeypatch.setattr(history, "read_sql", lambda **_: found)
    host = _host(workspace, Source())
    host.reported_figures = SimpleNamespace(
        command=SimpleNamespace(task=lambda: None, companies=lambda: ())
    )
    host.execute = lambda request, caller: data_question.route(
        WorkspaceOperationCall(host, request, caller)
    )
    request = PortfolioResearchOperationRequest(
        operation="DATA_ASK", sql=f"SELECT value FROM figure WHERE symbol = 'APP' AND {where}"
    )
    notes = data_question.route(WorkspaceOperationCall(host, request, "HUMAN"))["notes"]
    assert (str(worded("company_reports.nought_or_less")) in notes) == told


_TODAYS = ("", " AND until IS NULL", " AND (f.UNTIL IS NULL) ORDER BY value LIMIT 3")
_THEN = (
    " AND CAST(known_day AS DATE) <= DATE '2017-01-01'",
    " AND until IS NOT NULL",
    " AND NOT (until IS NULL)",
    " AND (until IS NULL) = false",
    " AND (until IS NULL OR until >= '2017-01-01')",
    " AND until IS NULL OR value > 0",
    " AND until IS NULL AND public_at < '2017-01-01'",
    " AND NOT EXISTS (SELECT 1 FROM figure g WHERE g.value = f.value AND until IS NULL)",
    " EXCEPT SELECT value FROM figure WHERE until IS NULL",
    " QUALIFY row_number() OVER (ORDER BY public_at) = 1",
)


@pytest.mark.proves("product_host.a_question_on_reports_says_how_far_they_are_read")
def test_a_statement_of_a_past_day_is_told_from_one_of_today() -> None:
    """However it is written: only `until IS NULL`, required by the whole statement, is today's."""
    asked = "SELECT value FROM figure f WHERE symbol = 'APP'"
    past = data_question.may_ask_of_a_past_day
    assert [one for one in _TODAYS if past(asked + one)] == []
    assert [one for one in _THEN if not past(asked + one)] == []
    assert past("SELECT v FROM figure AS f(s, n, a, b, v, u, p) WHERE p < '2017-01-01'")
    assert past("SELECT * FROM figure WHERE COLUMNS('unt.*') IS NOT NULL")


_OWN_WORDS: dict[str, tuple[str, str | None]] = {
    "a-word-it-lacks": ("figure ILIKE '%booking%'", "--phrase booking"),
    "one-of-two": ("lower(figure) LIKE '%revenue%' OR figure = 'paid_members'", "'paid members'"),
    "only-what-it-has": ("figure ILIKE '%net%income%' OR figure IN ('revenue')", None),
    "no-word": ("figure IS NOT NULL", None),
}


@pytest.mark.proves("product_host.an_answer_on_figures_says_what_it_never_holds")
@pytest.mark.parametrize("case", _OWN_WORDS, ids=str)
def test_a_word_that_is_no_figure_is_told_who_says_it(
    workspace: Path, sent: list[str], case: str
) -> None:
    """Also where another word of the statement brought rows: the figures held are named, and the
    one call that quotes the company's own filings, with its symbol and the word."""
    words, wanted = _OWN_WORDS[case]
    statement = f"SELECT DISTINCT figure FROM figure WHERE symbol = 'APP' AND ({words})"
    host = _host(workspace, Source())
    host.reported_figures = SimpleNamespace(
        command=SimpleNamespace(task=lambda: None, companies=lambda: ())
    )
    host.execute = lambda request, caller: data_question.route(
        WorkspaceOperationCall(host, request, caller)
    )
    request = PortfolioResearchOperationRequest(
        operation="DATA_ASK", experience_statement=statement
    )
    notes = data_question.route(WorkspaceOperationCall(host, request, "HUMAN"))["notes"]
    told = [note for note in notes if "alphalattice evidence search APP" in note]
    assert len(told) == (wanted is not None)
    if wanted is not None:
        assert notes[0] == told[0] and wanted in told[0] and "20 figures" in told[0]
