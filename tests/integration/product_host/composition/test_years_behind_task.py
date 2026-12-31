"""What comes between the years behind a first use and their end: other work, a source that does not
answer, a Host that stops, and the person's word. The whole of it, from the first portfolio to the
example's judgement, is one recorded journey's (`test_application`)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from typing import Any, ClassVar
from uuid import UUID

import numpy as np
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts import waits
from alphalattice.control.product_host.composition import strategy_judge_task
from alphalattice.control.product_host.composition import years_behind_task as owner
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.composition.strategy_judge_task import enter_example
from alphalattice.control.task_control.authored_file import keep
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.control.task_control.strategy_authoring import example
from alphalattice.control.task_control.strategy_file import STRATEGY
from alphalattice.control.workspace_runtime.network_access import set_network_access
from alphalattice.foundation.data_layer.history_file_results import judged_before, newest_try
from alphalattice.foundation.data_layer.history_file_tries import (
    FileFault,
    entry_of,
    fail,
    ledger,
    start,
)
from alphalattice.foundation.market_data_ops.runtime.filing_prices import FilingPrices
from alphalattice.foundation.market_data_ops.sources.filings import FilingMember, FundFiling
from alphalattice.foundation.market_data_ops.sources.providers import (
    HydrationEvidence,
    ProviderFetchError,
)
from alphalattice.foundation.market_data_ops.storage.filing_price_store import FilingPriceStore
from alphalattice.interface.local_application.cli_contract import command
from alphalattice.interface.local_application.goals import NASDAQ_100
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)
from alphalattice.investment.portfolio_strategy_lab.application import dated_trial, strategy_trial
from alphalattice.investment.portfolio_strategy_lab.application.dated_trial import YEARS_NOT_IN
from alphalattice.kernel.execution import Timers
from tests._support.development_universe import calendar_sessions
from tests._support.judged_strategies import served as served

TEST_SOURCE = "src/alphalattice/control/product_host/composition/years_behind_task.py"
COMPANIES = ("AAA", "BBB", "CCC")
FILED_ON = date(2026, 3, 31)


class _Prices:
    """The list's own prices, each company settled once it was read: what a later run finds."""

    settled: ClassVar[list[str]] = []
    splits: ClassVar[int] = 0
    """How many of them were read before a split their source does not tell yet."""

    def __init__(self, _database: object, _manifest: object, source: Any, **_: object) -> None:
        self.source = source

    def acquire_reference(self, *_: object, **__: object) -> str:
        return "older-reference"

    def acquire(self, *_: object, **__: object) -> dict[str, Any]:
        for name in COMPANIES:
            if name not in self.settled:
                self.source.fetch_hydration(
                    listing_id=name, provider_symbol=name, start=None, end=None
                )
                self.settled.append(name)
        return {"read": list(self.settled), "owed": self.splits}


def _served(start: date, end: date) -> HydrationEvidence:
    """One close of a hundred on every session asked for."""
    days = calendar_sessions(start, end)
    close = dict.fromkeys(("open", "high", "low", "close"), 100.0) | {"volume": 1_000_000}
    return HydrationEvidence(tuple({"session_date": day} | close for day in days), (), ())


def _filed(_list: str) -> tuple[FundFiling, ...]:
    """One report that names the three companies, which the workspace holds none of."""
    rows = [
        {"ticker": name, "as_filed_ticker": name, "isin": f"ISIN-{name}", "issuer": f"{name} Inc"}
        | {"filed_shares": "10", "filed_value_usd": "1000"}
        for name in COMPANIES
    ]
    members = tuple(FilingMember(str(at), row) for at, row in enumerate(rows, 1))
    places = tuple(member.source_key for member in members)
    link = "https://example.invalid/filed"
    return (FundFiling("filed", "NPORT-P", link, FILED_ON, FILED_ON, None, places, members),)


class _Years:
    """The owner over a Host's own Tasks, a first use begun this hour and a source that counts
    what it is asked."""

    def __init__(self, live: LocalPortfolioWebSession, patch: pytest.MonkeyPatch) -> None:
        self.live, self.ahead, self.asked = live, timedelta(), list[str]()
        self.session = live.session
        self.before: Callable[[str], None] = lambda _: None
        self.waiting = False
        begun = SimpleNamespace(
            declaration=SimpleNamespace(first_use_list=NASDAQ_100),
            state="OPEN",
            intent_registered_at=self.now(),
        )
        dispatcher = SimpleNamespace(
            clock=self.now, submit=live.dispatcher.submit, admit_idle=live.dispatcher.admit_idle
        )
        self.host: Any = SimpleNamespace(
            workspace_session=live.session,
            dispatcher=dispatcher,
            goals=SimpleNamespace(
                store=SimpleNamespace(first_use=lambda: begun), preparation_completed=lambda: True
            ),
            current_manifest=SimpleNamespace(decision_updates=("the example",)),
            market_source=self,
            judge_task=None,
        )
        registry = live.session.task_control_registry
        stamp = registry.turn_stamp
        patch.setattr(
            type(registry),
            "turn_stamp",
            lambda _: (*stamp()[:-1], "another" if self.waiting else ""),
        )
        _Prices.settled, _Prices.splits = [], 0
        self.timers = Timers(recheck_seconds=0.05)
        self.owner = owner.YearsBehind(self.host, self.timers)

    name = "yfinance"

    def fetch_hydration(self, *, provider_symbol: str, start: date, end: date, **_: object) -> Any:
        self.before(provider_symbol)
        self.asked.append(provider_symbol)
        if start is None:
            return None
        if provider_symbol == "SPY":
            return _served(max(start, end - timedelta(days=8)), end - timedelta(days=1))
        return _served(max(start, FILED_ON - timedelta(days=500)), end)

    def now(self) -> datetime:
        return datetime.now(UTC) + self.ahead

    def stands(self) -> tuple[str, str | None]:
        task = self.owner.command.task()
        return ("", None) if task is None else (task.lifecycle.value, task.failure_code)

    def until(self, lifecycle: str, code: str | None = None) -> None:
        waits.wait_until(
            lambda _: self.stands() == (lifecycle, code), timeout=60, what=f"{lifecycle} {code}"
        )

    def again(self) -> None:
        """A Host started since: a new owner over the Tasks the last one left."""
        self.owner.close(5.0)
        self.owner = owner.YearsBehind(self.host, self.timers)

    def close(self) -> None:
        self.owner.close(5.0)
        self.timers.close()


@pytest.fixture
def years(
    served: Callable[[str], LocalPortfolioWebSession], monkeypatch: pytest.MonkeyPatch
) -> Iterator[_Years]:
    live = served("years")
    live.start()
    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "0")  # its one source is the test's own
    monkeypatch.setattr(owner, "FilingPrices", _Prices)
    monkeypatch.setattr(owner, "shipped_fund_filings", lambda _: ())
    monkeypatch.setattr(owner, "example_has_years", lambda _: True)
    monkeypatch.setattr(owner, "newest_try", lambda *_: None)
    held = _Years(live, monkeypatch)
    try:
        yield held
    finally:
        held.close()
        live.stop()


@pytest.mark.proves("product_host.the_years_behind_go_on_after_what_comes_between")
def test_the_years_go_on_after_each_interruption_and_ask_for_nothing_twice(years: _Years) -> None:
    """Other work, a source that is offline, a Host that stops and a split its source does not
    tell yet, one after another: each leaves the company it stood at, holds no place against
    another Task, and is taken up again."""

    def another_waits(name: str) -> None:
        years.waiting = name == "AAA"

    years.before = another_waits
    years.owner.idle()
    years.until("BLOCKED", owner.GAVE_WAY)
    assert years.asked == ["AAA"] and years.owner.keeps_host()
    years.owner.idle()  # the other work still waits
    years.waiting = False

    def offline(_name: str) -> None:
        raise ProviderFetchError("data.fixture_unavailable", "No network.", retryable=True)

    years.before = offline
    years.owner.idle()
    years.until("BLOCKED", "data.fixture_unavailable")
    years.before = lambda _: None
    years.again()
    years.owner.idle()  # left alone for a while: a Host that starts asks no sooner
    waits.wait_until(
        lambda _: (years.owner._wake.seconds_until_due(years.now()) or 0) > 600,
        timeout=30,
        what="the source left alone",
    )
    assert years.stands() == ("BLOCKED", "data.fixture_unavailable")
    _Prices.splits = 1
    years.ahead = timedelta(minutes=16)
    years.until("BLOCKED", owner.UNSETTLED)
    _Prices.splits = 0
    years.ahead = timedelta(minutes=32)
    years.owner.idle()
    years.until("SUCCEEDED")
    assert years.asked == ["AAA", "BBB", "CCC"]
    assert not years.owner.keeps_host()
    assert (
        len(
            [
                t
                for t in years.session.task_control_registry.tasks()
                if t.task_kind == owner.YEARS_BEHIND_TASK_KIND
            ]
        )
        == 1
    )


@pytest.mark.proves("product_host.the_years_behind_go_on_after_what_comes_between")
def test_an_error_nobody_foresaw_keeps_no_host_up_and_costs_one_session(years: _Years) -> None:
    """An idle Host may stop although the years are still permitted; once another session has
    closed a new Task takes the failed one's place and asks for what is owed alone."""
    set_network_access(years.session.workspace, enabled=True, now=years.now())

    def breaks(name: str) -> None:
        if name == "BBB":
            raise KeyError("a fault of ours")

    years.before = breaks
    years.owner.idle()
    waits.wait_until(
        lambda _: years.stands()[0] == "RECOVERY_REQUIRED", timeout=60, what="the fault"
    )
    failed = years.owner.command.task()
    assert failed is not None and years.owner.command.permitted()
    assert not years.owner.keeps_host()
    waits.wait_until(
        lambda _: years.live.dispatcher.failure(failed.task_id), timeout=30, what="its own word"
    )
    years.before = lambda _: None
    years.owner.go_on(failed)
    assert years.owner.command.task() == failed  # not before another session has closed
    years.ahead = timedelta(days=5)  # past any weekend and its holiday
    years.owner.idle()
    years.until("SUCCEEDED")

    registry = years.session.task_control_registry
    assert registry.task(failed.task_id).lifecycle == "CANCELLED"
    assert years.asked == ["AAA", "BBB", "CCC"]


@pytest.mark.proves("product_host.the_years_behind_go_on_after_what_comes_between")
def test_the_persons_word_ends_the_years_and_a_yes_outlives_the_first_uses_hours(
    years: _Years, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Their word stops the years before a company, and keeps none whose prices are not committed
    yet; one committed stays whole. A yes goes on past the first use's hours; a cancel ends them."""
    workspace = years.session.workspace
    monkeypatch.setattr(owner, "FilingPrices", FilingPrices)
    monkeypatch.setattr(owner, "shipped_fund_filings", _filed)
    said_at = [""]
    settle = FilingPriceStore.settle

    def says(enabled: bool) -> None:
        set_network_access(workspace, enabled=enabled, now=years.now())

    def settled(
        store: FilingPriceStore, unit: str, *rest: Any, still: Callable[[], None], **named: Any
    ) -> None:
        def turn() -> None:
            """The writer's own turn: the word comes once it has begun."""
            still()
            if said_at[0] == f"writing {unit}":
                says(False)

        settle(store, unit, *rest, still=turn, **named)
        if said_at[0] == f"written {unit}":
            says(False)

    monkeypatch.setattr(FilingPriceStore, "settle", settled)

    def kept() -> list[str]:
        """The securities with a receipt, as the workspace's log holds them."""
        log, held = ledger()
        rows = log.read(
            "SELECT json_extract(spec, '$.unit') FROM definition"
            " WHERE family = 'filing_price_receipt' AND instr(name, ?) = 1 ORDER BY registered_seq",
            (held,),
        )
        return [str(unit) for (unit,) in rows]

    says(False)
    years.owner.idle()
    years.until("BLOCKED", owner.NOT_PERMITTED)
    assert years.asked == [] and not years.owner.keeps_host()

    reference, first = "reference/SPY", "ISIN-AAA"
    rounds = {
        "asked AAA": (["SPY", "AAA"], [reference]),
        f"writing {first}": (["AAA"], [reference]),
        f"written {first}": (["AAA"], [reference, first]),
    }
    years.before = lambda name: says(False) if said_at[0] == f"asked {name}" else None
    for moment, (asked, held) in rounds.items():
        said_at[0] = moment
        years.asked.clear()
        says(True)
        years.owner.idle()
        waits.wait_until(
            lambda _, asked=asked: years.asked == asked,
            timeout=60,
            what=moment,
        )
        years.until("BLOCKED", owner.NOT_PERMITTED)
        assert (years.asked, kept()) == (asked, held), moment
        assert not years.owner.keeps_host()

    years.asked.clear()
    years.ahead = timedelta(hours=25)
    assert not years.owner.command.permitted()
    says(True)
    assert years.owner.command.permitted()
    years.before = lambda name: setattr(years, "waiting", name == "BBB")
    years.owner.idle()
    years.until("BLOCKED", owner.GAVE_WAY)
    assert kept() == [reference, first, "ISIN-BBB"]
    task = years.owner.command.task()
    assert task is not None and years.live.dispatcher.request_cancel(task.task_id)
    years.until("CANCELLED", years.stands()[1])
    years.waiting = False
    years.owner.idle()
    years.again()
    years.owner.idle()
    waits.wait_until(lambda _: years.live.dispatcher.foreground_idle(), timeout=30, what="idle")
    assert years.stands()[0] == "CANCELLED" and years.asked == ["BBB"]


@pytest.mark.proves("product_host.the_years_behind_go_on_after_what_comes_between")
@pytest.mark.parametrize("missing", ("company", "reference"))
def test_a_split_after_the_prices_came_sends_the_years_back_before_the_first_verdict(
    years: _Years, monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    """The daily tells a split once the years are in and before their judge begins: the example's
    judge has no verdict, the years are read again and it is asked for again, at a moment after
    them. A judge that stopped for another reason is not asked for again."""
    workspace = years.session.workspace
    monkeypatch.setattr(owner, "newest_try", newest_try)
    (workspace / STRATEGY.checked).mkdir(parents=True)
    keep(workspace / STRATEGY.checked, example())
    trial = enter_example(workspace, example())
    years.host.judge_task = years.live.operations.judge_task
    began: list[int] = []

    def read(*_: object, known_us: int, **__: object) -> SimpleNamespace:
        """The list's market: one company read before a split at first, and none ever priced."""
        began.append(known_us)
        if missing == "reference" and len(began) == 1:
            raise DataError(
                "The earlier SPY reference prices have not arrived yet.",
                code="strategy_judge.reference_not_in_yet",
            )
        listed = SimpleNamespace(
            members=defaultdict(lambda: ("AAA",)),
            unpriced={},
            names={"AAA": SimpleNamespace(ticker="AAA", issuer="AAA Inc")},
            unasked=0,
            owed=len(began) == 1,
        )
        none = lambda _name, days: np.zeros(len(days), dtype=bool)
        return SimpleNamespace(listed=listed, symbols={}, priced=none)

    monkeypatch.setattr(strategy_trial, "is_dated", lambda _: True)
    monkeypatch.setattr(dated_trial, "own_list_since", lambda _: date.max)
    monkeypatch.setattr(dated_trial.DatedMarket, "read", read)

    def ran() -> list[tuple[str, str | None]]:
        return [
            (task.task_kind, task.failure_code)
            for task in years.session.task_control_registry.tasks()
            if task.task_kind in {owner.YEARS_BEHIND_TASK_KIND, owner.STRATEGY_JUDGE_TASK_KIND}
        ]

    whole = [
        (owner.YEARS_BEHIND_TASK_KIND, None),
        (
            owner.STRATEGY_JUDGE_TASK_KIND,
            YEARS_NOT_IN if missing == "company" else "strategy_judge.reference_not_in_yet",
        ),
        (owner.YEARS_BEHIND_TASK_KIND, None),
        (owner.STRATEGY_JUDGE_TASK_KIND, "strategy_judge.too_few_prices"),
    ]
    for count in range(1, len(whole) + 1):
        years.owner.idle()  # as the Host does whenever a Task has ended
        waits.wait_until(
            lambda _, n=count: ran() == whole[:n] and years.live.dispatcher.foreground_idle(),
            timeout=60,
            what=f"step {count}",
        )
    years.owner.idle()
    waits.wait_until(lambda _: years.owner._ended, timeout=30, what="the owner's end")
    assert ran() == whole
    # The judge that wanted the years names the Task that reads them; where none does yet, the
    # first use that brings them. Either way the same command goes on after it.
    tasks = years.session.task_control_registry.tasks()
    stopped, read = (tasks[at].task_id for at in (1, 2))
    stands = years.live.operations.status(stopped)
    assert str(read) in stands["detail"] and "strategy judge" in stands["detail"]
    status = {"operation": "STATUS", "task_id": str(read)}
    assert stands["next_requests"] == {"read": status, "wait": status | {"wait_seconds": 20}}
    monkeypatch.setattr(owner.YearsBehindCommand, "task", lambda _: None)
    none = years.live.operations.status(stopped)
    assert "first-use prepare" in none["next_commands"]["first_use"]
    assert none["next_action"] != stands["next_action"] and "strategy judge" in none["detail"]
    assert len(began) == 2 and began[1] > began[0]
    log, held = ledger()  # and only its first verdict waits so
    assert not judged_before(log, held, example().hash)
    entered = entry_of(log, trial)
    assert entered.state == "registered", "a run whose prices are not in is no try"
    run = {"judge": entered.params["judge"], "costs": entered.params["costs"]}
    start(log, held, trial, example().hash, **run, actor=("host", "test"))
    fail(log, held, trial, FileFault.OVER_TIME, actor=("host", "test"))
    assert judged_before(log, held, example().hash)


@pytest.mark.proves("composition.a_judgement_is_told_what_brings_its_years")
def test_a_judgement_without_its_years_is_told_what_brings_them_or_that_nothing_will(
    years: _Years, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One rule tells it and begins the reading: a Task, a yes or a first use that can bring the
    years is named, else that nothing here will, and the same command is offered no more."""
    asked = SimpleNamespace(
        first_use_list=NASDAQ_100, scope="", target_date=FILED_ON, objective="Show me."
    )
    first = SimpleNamespace(goal_id=UUID(int=7), state="OPEN", declaration=asked)
    ended = SimpleNamespace(state="ABANDONED", declaration=asked)
    large = SimpleNamespace(state="OPEN", declaration=SimpleNamespace(first_use_list="large"))
    begun: list[object] = []
    years.host.dispatcher.submit = begun.append
    gave_way, no_yes = ("BLOCKED", owner.GAVE_WAY), ("BLOCKED", owner.NOT_PERMITTED)
    for comes, task, of, stands, offers in (
        ("read", ("RUNNING", None), first, "portfolio", {"read", "wait"}),
        ("read", gave_way, first, "portfolio", {"read", "wait"}),
        ("read", ("RECOVERY_REQUIRED", "a fault"), first, "portfolio", {"read", "wait"}),
        ("held", no_yes, first, "portfolio, network off", {"network", "read"}),
        ("begins", None, first, "portfolio", {"tasks"}),
        ("first_use", None, first, "prepared", {"tasks", "first_use"}),
        ("first_use", None, None, "", {"tasks", "first_use"}),
        ("never", None, None, "prepared", {"workspace", "first_use_apart"}),
        ("never", None, large, "portfolio", {"workspace", "first_use_apart"}),  # the S&P 500
        ("never", None, ended, "prepared", {"workspace", "first_use_apart"}),
        ("never", ("CANCELLED", None), first, "portfolio", {"workspace", "first_use_apart"}),
        ("never", ("BLOCKED", "a fault"), first, "portfolio", {"workspace", "first_use_apart"}),
    ):
        read = task and SimpleNamespace(
            task_id=UUID(int=9), lifecycle=TaskLifecycle(task[0]), failure_code=task[1]
        )
        store = SimpleNamespace(first_use=lambda of=of: of)
        years.host.goals = SimpleNamespace(
            store=store, preparation_completed=lambda stands=stands: bool(stands)
        )
        years.host.current_manifest = SimpleNamespace(decision_updates="portfolio" in stands)
        yes = "network off" not in stands
        monkeypatch.setattr(owner.YearsBehindCommand, "permitted", lambda _, yes=yes: yes)
        monkeypatch.setattr(owner.YearsBehindCommand, "task", lambda _, read=read: read)
        way, case = years.owner.way_on(), (comes, task, stands)
        begun.clear()
        if task is None:
            years.owner.go_on(None)
        assert (years.owner.comes(), bool(begun)) == (comes, comes == "begins"), case
        assert way["next_requests"].keys() | way.get("next_commands", {}).keys() == offers, case
        assert all(command(asks) for asks in way["next_requests"].values()), case
        assert ("same command again" in way["detail"]) is (comes != "never"), case

    def lacks(*_: object, **__: object) -> None:
        raise DataError("prices of 3 companies are still to come in", code=YEARS_NOT_IN)

    # A file on names of the Nasdaq-100 reads the same years before it is entered.
    monkeypatch.setattr(strategy_judge_task, "checked_file", lambda *_: example())
    monkeypatch.setattr(strategy_judge_task, "checked_entry", lacks)
    entry = {"strategy_idea": "Hold them.", "strategy_label": "mine", "strategy_chance": 0.5}
    request = PortfolioResearchOperationRequest(
        operation="STRATEGY_JUDGE", strategy_file="mine", **entry
    )
    answer = years.live.operations.execute(request, caller="INSTALLED_AGENT")
    way = years.live.operations.years_behind.way_on()
    assert answer["failure_code"] == YEARS_NOT_IN and way.items() <= answer.items()
