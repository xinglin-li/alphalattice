"""`data fetch`: a question's companies by symbol or name, those of a list told from it, the others
brought under the workspace's own network setting."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.environment import held_offline
from alphalattice.control.product_host.composition import company_reports, data_question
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
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.market_data_ops.runtime import asked_names
from alphalattice.foundation.market_data_ops.sources.providers import YFinanceMarketDataProvider
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.interface.local_application.answers import ANSWERS
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    RequestProvenance,
    worded_refusal,
)
from alphalattice.interface.local_application.message_catalog import catalog_words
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
        review=SimpleNamespace(registry=SimpleNamespace(entries=entries)),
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
    approved = {"candidates": [{"symbol": one, "source_memberships": []} for one in ("KO", "LATE")]}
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


def _until(goal: str, hours: int) -> Callable[..., None]:
    def opened(workspace: Path, _host: Any, _patch: pytest.MonkeyPatch) -> None:
        until = NOW + timedelta(hours=hours)
        set_network_access(workspace, enabled=True, now=NOW, delegation=goal, until=until)

    return opened


def _set(enabled: bool) -> Callable[..., None]:
    return lambda workspace, *_: set_network_access(workspace, enabled=enabled, now=NOW) and None


def _said(*answers: tuple[str, str]) -> Callable[..., None]:
    return lambda _workspace, host, _patch: host.goals.store.decisions.extend(answers)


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


@pytest.mark.proves("composition.a_question_asked_is_the_yes_to_its_public_data")
def test_a_company_named_brings_its_reports_and_no_consent_is_kept(
    workspace: Path, sent: list[str]
) -> None:
    """They come with its prices and are not read again; one the SEC does not answer for keeps its
    prices and says so. After the person's stop, or over a consent that does not read, nothing is
    sent."""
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
